"""在 r58 和候选电话框架的真实 DEX 上按槽注入合成故障。"""
from functools import partial
from hashlib import sha256
from io import BytesIO
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
from zipfile import ZipFile

import marble_ims_startup as startup
from marble_phone_metadata import _policies, read
import test_marble_telephony_recovery as recovery
from test_marble_telephony_recovery import BASE, BIND, PARSE, Replay

ROOT = Path(__file__).resolve().parent
IMAGE = ROOT / 'linux-dsu/r58-background-trial/system.img'
PACKAGE = 'config_ims_package_override_string'
RCS = 'config_ims_rcs_package_override_string'
FAULTS = ('getSubId', 'getConfigForSubId', 'getString')
CALCULATE = 'calculateFeatureConfigurationChange'


class SlotReplay(Replay):
    def __init__(self, extracted, faults=None):
        super().__init__(extracted)
        self.faults = faults or {}
        self.scanned = []
        self.failed = []

    def invoke(self, name, args, caller):
        if caller == BIND and name == 'getSubId':
            self.scanned.append(args[1])
        # 在最后一个键抛出异常，确保前两个键已经读到的覆盖项不会生效。
        if (caller == BIND and name in ('getSubId', 'getConfigForSubId') or
                caller == PARSE and name == 'getString' and args[1] == RCS):
            slot = self.scanned[-1]
            if self.faults.get(slot) == name:
                if name == 'getConfigForSubId':
                    self.lookups.append(args[1])  # 计入已发起、未正常返回的查询。
                self.failed.append((slot, name))
                raise RuntimeError(f'slot {slot} {name}')
        return super().invoke(name, args, caller)


class StartupTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = read(IMAGE, startup.PATH)
        cls.candidate = startup.patch(cls.original)
        scratch = partial(TemporaryDirectory, dir=ROOT, prefix='.ims-dump.')
        with mock.patch.object(recovery, 'TemporaryDirectory', scratch):
            cls.old, cls.new = map(recovery.methods, (cls.original, cls.candidate))

    def test_one_failed_slot_still_finishes_scan(self):
        for slot, fault in product((0, 1), FAULTS):
            with self.subTest(slot=slot, fault=fault):
                s = SlotReplay(self.new, {slot: fault})
                s.config[s.subs[slot]][PACKAGE] = 'broken'
                s.run()
                self.assertEqual(s.failed, [(slot, fault)])
                self.assertEqual(s.scanned, [0, 1])
                self.assertEqual(s.current[slot], -1)
                self.assertEqual(s.current[1-slot], s.subs[1-slot])
                expected = [s.subs[1-slot]] if fault == 'getSubId' else s.subs
                self.assertEqual(s.lookups, expected)
                self.assertFalse(s.overrides or s.queries)
                self.assertTrue(s.fields['mCarrierConfigReceived'])
                self.assertEqual(s.changes, ['updateBoundDeviceServices', CALCULATE])

    def test_r58_aborts_before_peer_or_final_recalculation(self):
        for slot, fault in product((0, 1), FAULTS):
            with self.subTest(slot=slot, fault=fault):
                s = SlotReplay(self.old, {slot: fault})
                s.config[s.subs[slot]][PACKAGE] = 'broken'
                with self.assertRaisesRegex(RuntimeError, f'slot {slot} {fault}'):
                    s.run()
                self.assertEqual(s.scanned, [0] if slot == 0 else [0, 1])
                self.assertEqual(s.current, [-1, -1] if slot == 0 else [11, -1])
                self.assertNotIn(CALCULATE, s.changes)

    def test_peer_metadata_or_pending_dynamic_query(self):
        for slot, fault, metadata in product((0, 1), FAULTS, (True, False)):
            with self.subTest(slot=slot, fault=fault, metadata=metadata):
                s = SlotReplay(self.new, {slot: fault})
                peer = 1 - slot
                s.current[slot] = 77
                s.config[s.subs[slot]][PACKAGE] = 'broken'
                s.config[s.subs[peer]][RCS] = 'peer'
                service = {'featureFromMetadata': metadata}
                s.services['peer'] = service
                s.run()
                self.assertEqual(s.failed, [(slot, fault)])
                self.assertEqual(s.current[slot], 77)
                self.assertEqual(s.current[peer], s.subs[peer])
                self.assertEqual(s.overrides, [['peer', peer, 2]])
                self.assertEqual(s.queries, [] if metadata else [service])
                self.assertEqual(s.changes, [CALCULATE] if metadata else [])

    def test_both_fail_then_broadcast_updates_and_clears(self):
        for first, second in product(FAULTS, repeat=2):
            with self.subTest(first=first, second=second):
                s = SlotReplay(self.new, {0: first, 1: second})
                s.current[1] = 77
                s.run()
                self.assertEqual(s.failed, [(0, first), (1, second)])
                self.assertEqual(s.current, [-1, 77])
                self.assertFalse(s.fields['mCarrierConfigReceived'])
                self.assertFalse(s.overrides or s.queries or s.changes)
                s.run(BASE, 2, [s.fields, 0, 33])
                s.run(BASE, 2, [s.fields, 1, -1])
                self.assertEqual(s.current, [33, -1])
                self.assertEqual(s.lookups[-2:], [33, -1])
                self.assertEqual(s.changes, ['updateBoundDeviceServices', 'updateBoundServices'] * 2)

    def test_normal_scan_unchanged(self):
        cases = ('default', 'missing', 'locked', 'unapplied', 'swapped', 'metadata', 'dynamic')
        for pair in product(cases, repeat=2):
            with self.subTest(slots=pair):
                before, after = SlotReplay(self.old), SlotReplay(self.new)
                for s in (before, after):
                    for slot, kind in enumerate(pair):
                        sub = s.subs[slot]
                        if kind == 'missing':
                            s.config[sub] = None
                        elif kind == 'locked':
                            s.states[slot] = 2
                        elif kind == 'unapplied':
                            s.config[sub]['applied'] = False
                        elif kind == 'swapped':
                            s.fresh[slot] = 44
                        elif kind in ('metadata', 'dynamic'):
                            s.config[sub][PACKAGE] = kind
                            s.services[kind] = {'featureFromMetadata': kind == 'metadata'}
                    s.run()
                for attr in ('scanned', 'lookups', 'current', 'fields', 'overrides', 'queries', 'changes'):
                    self.assertEqual(getattr(before, attr), getattr(after, attr), attr)

    def test_do_not_swallow_commit_or_broadcast_failures(self):
        for name in ('setSubId', 'updateBoundDeviceServices', 'setCarrierConfiguredPackageName',
                     'scheduleQueryForFeatures', CALCULATE):
            with self.subTest(name=name):
                s = SlotReplay(self.new)
                s.fail = name
                if name in ('setCarrierConfiguredPackageName', 'scheduleQueryForFeatures'):
                    s.config[11][RCS] = 'dynamic'
                    s.services['dynamic'] = {'featureFromMetadata': False}
                with self.assertRaises(RuntimeError):
                    s.run()
        s = SlotReplay(self.new)
        s.fail = 'getConfigForSubId'
        with self.assertRaises(RuntimeError):
            s.run(BASE, 2, [s.fields, 1, 22])

    def test_only_startup_read_guard_and_preserved_policies(self):
        old, catches, before, _ = self.old
        new, updated, after, _ = self.new
        self.assertEqual(old, new)
        self.assertEqual(catches[BIND], [])
        self.assertEqual(updated, catches | {BIND: [(0xa, 0x18, 0x97)]})
        self.assertIn('bindCarrierServicesIfAvailable', new['ImsResolver.initializeInternal'][0xad])
        self.assertIn('marbleRestoreDefault', new[BIND][0x18])
        self.assertEqual(new[BIND][0x97], 'add-int/lit8 v1, v1, #int 1')
        owners, original = _policies(before)
        classes, patched = _policies(after)
        self.assertEqual(classes, owners)
        self.assertEqual(len(original), 47638)
        self.assertEqual(sum(bool(flags & 0x20) for _, flags, _ in original.values()), 2391)
        self.assertEqual(original.keys(), patched.keys())
        for key, (access, flags, _) in original.items():
            self.assertEqual(patched[key][:2], (access, flags), key)

    def test_jar_tree_and_source_pins(self):
        tree = read(IMAGE, startup.TREE)
        updated = startup.patch_tree(tree, self.original)
        self.assertEqual(updated, startup.metadata(self.candidate))
        self.assertEqual(sha256(updated).hexdigest(), startup.TREE_TARGET)
        with ZipFile(BytesIO(self.original)) as a, ZipFile(BytesIO(self.candidate)) as b:
            self.assertEqual(a.namelist(), b.namelist())
            self.assertIsNone(b.testzip())
            self.assertEqual([key for key in a.namelist() if a.read(key) != b.read(key)], ['classes.dex'])
        with self.assertRaises(ValueError):
            startup.patch(self.candidate)
        with self.assertRaises(ValueError):
            startup.patch_tree(updated, self.original)
        with self.assertRaises(ValueError):
            startup.patch_tree(tree, self.candidate)
