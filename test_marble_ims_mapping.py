"""在 radio-touch 电话 DEX 上回放读取配置时换卡、反向映射滞后和广播恢复。"""
from hashlib import sha256
from itertools import product
from unittest import TestCase

import marble_ims_mapping as mapping
import marble_radio_death as radio
from marble_phone_metadata import read, _policies
from r47_sim import metadata
from test_marble_ims_startup import IMAGE, PACKAGE, RCS, CALCULATE, FAULTS, SlotReplay
from test_marble_telephony_recovery import BASE, BIND, PARSE, methods

MMTEL = 'config_ims_mmtel_package_override_string'


class MappingReplay(SlotReplay):
    def __init__(self, dex, faults=None):
        super().__init__(dex, faults)
        self.recheck_failure = None
        self.trace = []

    def invoke(self, name, args, caller):
        if caller == BIND and name == 'getSubId' and args[0] == 'slots' and args[1] in self.scanned:
            slot = args[1]
            self.trace.append(('forward', slot))
            if self.recheck_failure == ('forward', slot):
                raise RuntimeError('forward')
            return self.fresh[slot]
        if caller == BIND and name == 'getSlotIndex':
            slot = self.scanned[-1]
            self.trace.append(('reverse', slot))
            if self.recheck_failure == ('reverse', slot):
                raise RuntimeError('reverse')
        if caller == PARSE and name == 'getString' and args[1] == RCS:
            self.trace.append(('parse', self.scanned[-1]))
        if name == 'setSubId':
            self.trace.append(('write', args[1]))
        return super().invoke(name, args, caller)


class MappingTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = radio.patch(read(IMAGE, radio.PATH))
        cls.before = methods(cls.source)
        cls.jar = mapping.patch(cls.source)
        cls.after = methods(cls.jar)

    def test_jar_tree_and_guard_scope(self):
        old, catches, before, _ = self.before
        new, updated, after, _ = self.after
        self.assertEqual(old | {BIND: new[BIND]}, new)
        self.assertEqual(updated, catches | {BIND: [(0xa, 0x32, 0xb1)]})
        self.assertIn('marbleRestoreDefault:', new[BIND][0x32])
        self.assertEqual(new[BIND][0xb1], 'add-int/lit8 v1, v1, #int 1')
        owners, original = _policies(before)
        classes, current = _policies(after)
        self.assertEqual(classes, owners)
        self.assertEqual(len(current), 47639)
        self.assertEqual(current.keys(), original.keys())
        for name, value in original.items():
            self.assertEqual(current[name][:2], value[:2], name)
        tree = metadata(self.source)
        self.assertEqual(mapping.patch_tree(tree, self.source), metadata(self.jar))
        self.assertEqual(sha256(after).hexdigest(), mapping.DEX_TARGET)
        with self.assertRaises(ValueError): mapping.patch(self.jar)
        with self.assertRaises(ValueError): mapping.patch_tree(tree[:-1], self.source)

    def test_stale_override(self):
        for slot, issue in product((0, 1), ('moved', 'removed', 'replaced', 'invalid', 'sentinel', 'forward', 'reverse')):
            with self.subTest(slot=slot, issue=issue):
                s = MappingReplay(self.after)
                sub = s.subs[slot]
                if issue in ('invalid', 'sentinel'):
                    sub = -1 if issue == 'invalid' else 0x7fffffff
                    s.subs[slot] = s.fresh[slot] = sub
                    s.reverse[sub] = slot
                if issue == 'moved': s.reverse[sub] = 1 - slot
                if issue == 'removed': s.reverse[sub] = -1
                if issue == 'replaced': s.fresh[slot] = 44
                if issue in ('forward', 'reverse'): s.recheck_failure = (issue, slot)
                s.current[slot] = 77
                s.config[sub] = {'applied': True, RCS: 'old'}
                s.services['old'] = {'featureFromMetadata': False}
                s.run()
                self.assertEqual(s.overrides, [], '换卡或复核失败后仍写入旧 IMS 包名')
                self.assertFalse(s.queries)
                self.assertNotIn(('write', slot), s.trace)
                self.assertEqual(s.current[slot], 77)
                self.assertEqual(s.current[1-slot], s.subs[1-slot])
                self.assertEqual(s.scanned, [0, 1])
                self.assertEqual(s.lookups, s.subs)
                self.assertEqual(s.changes, ['updateBoundDeviceServices', CALCULATE])

    def test_peer_feature_state_preserved(self):
        for slot, key, dynamic, old_dynamic in product((0, 1), (PACKAGE, RCS, MMTEL), (False, True), (False, True)):
            with self.subTest(slot=slot, key=key, dynamic=dynamic, old_dynamic=old_dynamic):
                s = MappingReplay(self.after)
                peer = 1-slot
                s.fresh[slot] = 44
                s.config[s.subs[slot]][key] = 'old'
                s.config[s.subs[peer]][RCS] = 'peer'
                s.services['old'] = {'featureFromMetadata': not old_dynamic, 'id': 'old'}
                s.services['peer'] = {'featureFromMetadata': not dynamic, 'id': 'peer'}
                s.run()
                self.assertEqual(s.overrides, [['peer', peer, 2]])
                self.assertEqual(s.current[slot], -1)
                self.assertEqual(s.queries, [s.services['peer']] if dynamic else [])
                self.assertEqual(s.changes, [] if dynamic else [CALCULATE])

    def test_both_stale_then_normal_broadcast(self):
        s = MappingReplay(self.after)
        for sub in s.subs:
            s.config[sub][PACKAGE] = 'old'
        s.fresh = [44, 55]
        s.run()
        self.assertEqual(s.current, [-1, -1])
        self.assertFalse(s.fields['mCarrierConfigReceived'] or s.overrides or s.queries or s.changes)
        s.run(BASE, 2, [s.fields, 0, 44])
        s.run(BASE, 2, [s.fields, 1, -1])
        self.assertEqual(s.current, [44, -1])
        self.assertEqual(s.changes, ['updateBoundDeviceServices', 'updateBoundServices'] * 2)

    def test_stable_and_default_paths(self):
        for key, dynamic in product((None, PACKAGE, MMTEL, RCS, 'both'), (True, False)):
            old, new = MappingReplay(self.before), MappingReplay(self.after)
            for s in (old, new):
                if key:
                    s.current[0] = 77
                    s.states[0] = 2
                    s.config[11] = {'applied': False, key: 'carrier'}
                    if key == 'both': s.config[11] = {MMTEL: 'carrier', RCS: 'chat'}
                    s.services['carrier'] = {'featureFromMetadata': not dynamic}
                s.run()
            for attr in ('current', 'fields', 'overrides', 'queries', 'changes', 'lookups', 'scanned'):
                self.assertEqual(getattr(old, attr), getattr(new, attr), attr)
            self.assertEqual(new.trace[:4], [('parse', 0), ('reverse', 0), ('forward', 0), ('write', 0)] if key
                             else [('parse', 0), ('write', 0), ('parse', 1), ('write', 1)])
            self.assertEqual(new.trace.count(('forward', 0)), int(bool(key)))
            self.assertNotIn(('forward', 1), new.trace)

    def test_read_and_commit_exceptions(self):
        for slot, fault in product((0, 1), FAULTS):
            s = MappingReplay(self.after, {slot: fault})
            s.run()
            self.assertEqual(s.failed, [(slot, fault)])
            self.assertEqual(s.current[1-slot], s.subs[1-slot])
            self.assertEqual(s.current[slot], -1)
        for fault in ('setSubId', 'setCarrierConfiguredPackageName', 'scheduleQueryForFeatures',
                      'updateBoundDeviceServices', CALCULATE):
            s = MappingReplay(self.after)
            s.fail = fault
            if fault != 'updateBoundDeviceServices': s.config[11][RCS] = 'carrier'
            with self.assertRaises(RuntimeError): s.run()
