"""用合成对象执行 r53 的登记、清理及特殊文件回调路径。"""
from hashlib import sha256
from itertools import permutations, product
from unittest import TestCase

import marble_card_lifecycle as lifecycle

from test_marble_special_files import Batch, IMAGE, methods, read, special


class Record(dict):
    def __init__(self, slot=0, profile=None):
        super().__init__(marblePending=0, marbleRetired=0, mParentApp=profile)
        self.slot = slot
        self.destroyed = False


    # DEX 的 if-eq 比较对象引用，两个实例字段相同时也不能相等。
    def __eq__(self, other): return self is other
    def __ne__(self, other): return self is not other


class Sim(Record):
    pass


class Ruim(Record):
    pass


class Card(Batch):
    types = {'HwSIMRecords': Sim, 'HwRuimRecords': Ruim}

    def __init__(self, code):
        super().__init__(code)
        self.fields.update(mSimRecords=[0, 0], mRuimRecords=[0, 0], mCarrierPolicyRule=[0, 0],
                           mCarrierPolicyUpdated=[0, 0], mContext=self)
        self.cleaned = []
        self.mode = [set(), set()]
        self.cdma = [False, False]
        self.recheck = []
        self.euicc = False
        self.removed = []
        self.updates = []
        self.attempted_callbacks = []
        self.data = [dict(mSpecialFiles=[]) for _ in range(2)]
        for card in self.data: self.execute('resetRecords', {2: card})

    def field(self, obj, name):
        if name == 'mHwCarrierCardManager': return self
        if name == 'mIccRecordsInner': return obj
        if isinstance(obj, dict): return obj[name]
        return super().field(obj, name)

    def message(self, obj, what=4):
        event = dict(what=what, data=dict(match_path='path', match_file='file'))
        # 进入原 Message.setData 后的片段，在读取文件处理器前停止。
        code = self.code['loadSpecialPathFile']
        stop = next(pc for pc, op in code.items() if 'mFh:' in op)
        self.execute('loadSpecialPathFile', {4: event, 6: event['data'], 12: obj, 15: what}, 0x6b, stop)
        return event

    def dispatch(self, obj, success, event=None):
        if event is None: event = self.message(obj)
        event['obj'] = dict(ok=success)
        self.execute('handleMessage', {17: {'this$0': obj}, 18: event})

    def update(self, obj):
        self.execute('updateCarrierFile', {1: obj, 2: obj.slot, 3: 2, 4: 'synthetic'})
        self.execute('updateCarrierFileIfNeed', {3: {'this$0': obj, 'mSimRecords': obj}})

    def register(self, slot, obj):
        self.execute('reportIccRecordInstance', {3: self, 4: slot, 5: obj})

    def destroy(self, slot, obj):
        self.execute('destory', {3: self, 4: slot, 5: obj})

    def invoke(self, name, args):
        if name == 'marblePrepareRecord': return self.execute(name, dict(enumerate(args, 6)))
        if name == 'marbleClearPolicy': return self.execute(name, dict(enumerate(args, 2)))
        if name in ('marbleResetGsm','marbleResetCdma'): return self.execute(name, {2: self.data[args[0]-1]})
        if name in ('marbleProfile', 'marbleStartBatch', 'marbleEnqueue'):
            return self.execute(name, dict(enumerate(args, 1)))
        if name == 'marbleConsume': return self.execute(name, dict(enumerate(args, 2)))
        if name == 'getUiccProfileHw': return [args[0]]
        if name == 'getUiccProfile': return args[0][0]
        if name in ('getData','peekData'): return args[0]['data']
        if name == 'put': args[0][id(args[1])] = args[2]; return
        if name == 'remove': return args[0].pop(id(args[1]), 0)
        if name == 'getImsiHw': return 'synthetic'
        if name == 'setSingleModeCdmaCard': self.mode[args[1]].add('single'); return
        if name in ('marbleAllowsRecord', 'marbleCurrentSim'):
            return self.execute(name, {2: self, 3: args[1], 4: args[2]})
        if name == 'clear': return args[0].clear()
        if name == 'equals': return args[0] == args[1]
        if name == 'isCDMAValid': return self.execute(name, {4: args[0]})
        if name == 'getSlotId': return args[0].slot
        if name == 'judgeIfDestroyed': return args[0].destroyed
        if name == 'from': return args[0]
        if name == 'getResult': return b'synthetic'
        if name == 'bytesToHexString': return args[0].hex()
        if name == 'getException': return 0 if args[0]['ok'] else 'error'
        if name == 'getString': return args[0][args[1]]
        if name == 'log': return
        if name == '-$$Nest$sfgetHW_DBG': return False
        if name == 'addSpecialFileResult':
            self.attempted_callbacks.append(tuple(args[1:]))
            return self.execute(name, dict(enumerate(args, 3)))
        if name in ('updateCarrierFile', 'updateCarrierFileIfNeed'):
            self.updates.append(tuple(args[1:]))
            return
        if name == 'hasSystemFeature': return self.euicc
        if name == 'getPackageManager': return self
        if name == 'destory': return self.destroy(args[1], args[2])
        if name == 'destoryAndUpdateSimFileInfo': self.removed.append(args[1]); return
        if name == 'checkSimMatchInfo': self.recheck.append(args[1]); return
        if name == 'dispose':
            idx = args[0] - 1
            self.execute('resetRecords', {2: self.data[idx]})
            self.cleaned.append(idx)
            self.mode[idx].clear()
            self.cdma[idx] = False
            return
        if name in ('setGsmCardMode', 'seCDMACardMode'):
            modes = self.mode[args[0] - 1]
            key = 'mHasGsmMode' if name == 'setGsmCardMode' else 'mHasCDMAMode'
            self.data[args[0] - 1][key] = args[1]
            (modes.add if args[1] else modes.discard)(name)
            return
        if name == 'setCDMAValid':
            self.data[args[0] - 1]['mIsCDMAValid'] = args[1]
            self.cdma[args[0] - 1] = bool(args[1])
            return
        return super().invoke(name, args)

    def mark_loaded(self, slot):
        self.fields['mCarrierPolicyRule'][slot] = object()
        self.fields['mCarrierPolicyUpdated'][slot] = 1
        self.state[slot] = 2


class LifecycleTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jar = read(IMAGE, special.PATH)
        cls.old = methods(cls.jar)[1]
        cls.patched = lifecycle.patch(cls.jar)
        cls.dex, cls.new = methods(cls.patched)

    def test_overlap_baseline(self):
        for slot in (0, 1):
            b = Card(self.old)
            old, current = Sim(), Sim()
            b.register(slot, old)
            b.mark_loaded(slot)
            old_rule = b.fields['mCarrierPolicyRule'][slot]
            b.register(slot, current)
            self.assertIs(b.fields['mCarrierPolicyRule'][slot], old_rule)
            self.assertTrue(b.fields['mCarrierPolicyUpdated'][slot])
            b.start(slot, [('path', 'file')], [True])
            b.destroy(slot, old)
            self.assertIs(b.fields['mSimRecords'][slot], current)
            self.assertEqual(b.cleaned, [slot])
            self.assertEqual(b.count[slot], 0)
            self.assertFalse(b.mode[slot])

    def test_normal_lifecycle(self):
        b = Card(self.old)
        old, current = Sim(), Sim()
        b.register(0, old)
        b.mark_loaded(0)
        b.register(0, old)
        self.assertTrue(b.fields['mCarrierPolicyUpdated'][0])
        b.destroy(0, old)
        b.register(0, current)
        self.assertEqual(b.cleaned, [0])
        self.assertFalse(b.fields['mCarrierPolicyUpdated'][0])
        self.assertEqual(b.mode[0], {'setGsmCardMode'})
        cdma = Ruim()
        b.register(0, cdma)
        self.assertTrue(b.cdma[0])
        b.destroy(0, cdma)
        self.assertEqual(b.recheck, [0])
        self.assertFalse(b.cdma[0])
        self.assertEqual(b.mode[0], {'setGsmCardMode'})

    def test_replacement_equivalent_to_dispose_first(self):
        for slot, euicc in product((0, 1), repeat=2):
            old, current, other, cdma = Sim(slot), Sim(slot), Sim(1-slot), Ruim()
            reference, candidate = Card(self.old), Card(self.new)
            for b in (reference, candidate):
                b.euicc = euicc
                b.register(1-slot, other)
                b.register(slot, old)
                b.mark_loaded(slot)
                b.register(slot, old)
                self.assertTrue(b.fields['mCarrierPolicyUpdated'][slot])
                b.start(1-slot, [('path', 'file')], [True])
                if b is reference: b.destroy(slot, old)
                b.register(slot, current)
                self.assertEqual(b.cleaned, [slot])
                self.assertFalse(b.fields['mCarrierPolicyRule'][slot])
                self.assertFalse(b.fields['mCarrierPolicyUpdated'][slot])
                self.assertFalse(b.state[slot])
                self.assertEqual(b.removed, [slot] if euicc else [])
                self.assertIs(b.fields['mSimRecords'][slot], current)
                b.register(slot, cdma)
                b.start(slot, [('path', 'file')], [True])
                if b is candidate: b.destroy(slot, old)
                self.assertEqual(b.cleaned, [slot])
                self.assertEqual(b.count, [1, 1])
                self.assertEqual(b.state, [1, 1])
            self.assertEqual(candidate.mode, reference.mode)
            self.assertEqual(candidate.cdma, reference.cdma)
            self.assertEqual(candidate.removed, reference.removed)
            self.assertEqual(candidate.fields['mRuimRecords'], reference.fields['mRuimRecords'])

    def test_current_and_old_delivery(self):
        for code, slot, success in product((self.old, self.new), (0, 1), (False, True)):
            b = Card(code)
            old, current = Sim(slot), Sim(slot)
            b.register(slot, old)
            b.register(slot, current)
            b.start(slot, [('path', 'file')], [True])
            self.assertEqual(code['events'][4], 0x1e)
            b.dispatch(old, success)
            self.assertEqual(b.count[slot], 0 if code is self.old else 1)
            self.assertEqual(len(b.attempted_callbacks), int(code is self.old))
            b.dispatch(current, success)
            self.assertEqual(b.completed, [slot])
            self.assertEqual(b.count, [0, 0])
            self.assertEqual(b.attempted_callbacks[-1],
                             (int(success), 'path', 'file', b'synthetic'.hex() if success else 0, slot))

    def test_repeated_replacement(self):
        for slot, order in product((0, 1), permutations(('first', 'second', 'current'))):
            b = Card(self.new)
            sims = {name: Sim(slot) for name in ('first', 'second', 'current')}
            for obj in sims.values():
                b.register(slot, obj)
                b.start(slot, [('path', 'file'), ('other', 'id')], [True, False])
            for name in order:
                obj = sims[name]
                if name != 'current': b.destroy(slot, obj)
                b.update(obj)
                b.dispatch(obj, name == 'current')
            self.assertEqual(b.cleaned, [slot, slot])
            self.assertEqual(b.completed, [slot])
            self.assertEqual(len(b.attempted_callbacks), 1)
            self.assertEqual(b.attempted_callbacks[0][0], 1)
            self.assertEqual(b.updates, [(slot, 2, 'synthetic'), (slot, sims['current'])])

    def test_current_ruim_and_invalid(self):
        for code in (self.old, self.new):
            b = Card(code)
            sim, cdma = Sim(), Ruim()
            for slot in (-1, 2):
                b.register(slot, sim)
                b.destroy(slot, sim)
            self.assertEqual(b.fields['mSimRecords'], [0, 0])
            b.register(0, sim)
            b.register(0, cdma)
            b.destroy(0, cdma)
            self.assertEqual(b.recheck, [0])
            self.assertEqual(b.mode[0], {'setGsmCardMode'})
            b.destroy(0, sim)
            self.assertEqual(b.cleaned, [0])
            self.assertEqual(b.fields['mSimRecords'], [0, 0])
            self.assertEqual(b.mode[0], set())
        for slot in (-1, 2, 1, 0):
            self.assertEqual(b.invoke('marbleAllowsRecord', (b, slot, sim)), int(slot in (0, 1)))
            self.assertFalse(b.invoke('marbleAllowsRecord', (b, slot, 0)))

    def test_dual_replacement_preserves_ruim_fields(self):
        for slot in (0, 1):
            for code in (self.old, self.new):
                b = Card(code)
                old, current, cdma = Sim(slot), Sim(slot), Ruim()
                b.register(slot, old)
                b.register(slot, cdma)
                card = b.data[slot]
                card.update(mCImsi='cdma', mCMccmnc='test')
                b.register(slot, current)
                if code is self.new: b.destroy(slot, old)
                card.update(mGMccmnc='ordinary', mGImsi='gsm', mIccid='opaque', mRecordFlag=2)
                self.assertEqual(b.execute('getRecordFlag', {2: card}) & 7, 7)
                self.assertEqual((card['mCImsi'], card['mCMccmnc']), ('cdma', 'test'))
                self.assertTrue(card['mHasCDMAMode'])
                self.assertIs(b.fields['mRuimRecords'][slot], cdma)
                self.assertFalse(b.cleaned)

    def test_disabled_slot_reuse_and_conflict(self):
        for slot in (0, 1):
            b = Card(self.new)
            sim = Sim(slot)
            b.register(slot, sim)
            b.destroy(slot, sim)
            b.update(sim)
            self.assertEqual(b.updates, [(slot, 2, 'synthetic'), (slot, sim)])
            b.dispatch(sim, False)
            self.assertEqual(b.count, [0, 0])
            self.assertFalse(b.results)
            b.register(slot, Sim(slot))
            b.update(sim)
            self.assertEqual(len(b.updates), 2)

    def test_late_same_instance_does_not_complete_next_batch(self):
        for slot, failure, code in product((0, 1), (False, True), (self.old, self.new)):
            b, sim = Card(code), Sim(slot)
            b.register(slot, sim)
            b.start(slot, [('path', 'file')], [True])
            stale = b.message(sim)
            b.destroy(slot, sim)
            b.register(slot, sim)
            b.start(slot, [('path', 'file')], [True])
            current = b.message(sim)
            b.dispatch(sim, not failure, stale)
            self.assertEqual(b.count[slot], int(code is self.new))
            self.assertEqual(b.completed, [slot] if code is self.old else [])
            b.dispatch(sim, failure, current)
            self.assertEqual(b.completed, [slot])
            self.assertEqual(b.results[0][-1], b'synthetic'.hex() if failure == (code is self.new) else 0)

    def test_batch_marker_one_per_request(self):
        b = Card(self.new)
        sim, peer = Sim(), Sim(1)
        b.register(0, sim)
        b.register(1, peer)
        old = []
        for n in range(1, 9):
            b.start(0, [('path','file')] * 3, [True, False, True])
            a, c = b.message(sim), b.message(sim)
            self.assertIsNot(a['data'], c['data'])
            self.assertEqual(len(sim['marblePending']), 2)
            b.message(sim, 3)
            self.assertEqual(len(sim['marblePending']), 2)
            self.assertEqual(peer['marblePending'], 0)
            for item in old: b.dispatch(sim, True, item)
            self.assertEqual(b.count[0], 2)
            b.dispatch(sim, False, c)
            self.assertEqual(b.count[0], 1)
            old.append(a)
            b.destroy(0, sim)
            b.register(0, sim)
        self.assertEqual(b.completed, [])

    def test_dual_replacement_invalidates_only_stale_results(self):
        for slot in (0,1):
            b = Card(self.new)
            old, new, cdma = Sim(slot), Sim(slot), Ruim()
            b.register(slot, old)
            b.register(slot, cdma)
            card = b.data[slot]
            gsm = ('mGImsi', 'mGMccmnc', 'mIccid', 'mSpn', 'mGid1', 'mGid2')
            card.update(dict.fromkeys(gsm, 'old'), mRecordFlag=122, mCImsi='cdma', mCMccmnc='test')
            files = card['mSpecialFiles'] = ['old']
            b.mark_loaded(slot)
            b.start(slot, [('path','file')], [True])
            stale = b.message(old)
            b.register(slot, old)
            self.assertEqual(b.count[slot], 1)
            b.register(slot, new)
            b.destroy(slot, old)
            self.assertFalse(b.fields['mCarrierPolicyUpdated'][slot])
            self.assertFalse(b.fields['mCarrierPolicyRule'][slot])
            self.assertEqual((b.count[slot], b.state[slot]), (0, 0))
            self.assertTrue(all(not card[key] for key in gsm))
            self.assertEqual((card['mRecordFlag'], card['mSpecialFiles']), (0, []))
            self.assertEqual(files, ['old'])
            self.assertEqual((card['mCImsi'], card['mCMccmnc']), ('cdma', 'test'))
            self.assertEqual(b.execute('getRecordFlag', {2: card}) & 7, 0)
            b.start(slot, [('path','file')], [True])
            b.dispatch(old, True, stale)
            self.assertEqual(b.count[slot], 1)
            b.dispatch(new, True)
            self.assertEqual(b.completed, [slot])
            self.assertFalse(b.removed)

    def test_duplicate_completion_does_not_consume_another_file(self):
        for slot, ok in product((0, 1), (False, True)):
            b, sim = Card(self.new), Sim(slot)
            b.register(slot, sim)
            b.start(slot, [('path', 'file')] * 2, [True, True])
            first, second = b.message(sim), b.message(sim)
            b.dispatch(sim, ok, first)
            b.dispatch(sim, not ok, first)
            b.dispatch(sim, ok, dict(first))
            b.dispatch(sim, ok, dict(first, data=dict(first['data'])))
            self.assertEqual(b.count[slot], 1)
            self.assertFalse(b.completed)
            b.dispatch(sim, not ok, second)
            self.assertEqual(b.completed, [slot])
            self.assertEqual(len(b.attempted_callbacks), 2)
            self.assertFalse(sim['marblePending'])

    def test_replaced_ruim_cannot_reset_current_record(self):
        for slot, code in product((0,1), (self.old, self.new)):
            b = Card(code)
            profile = object()
            sim, old, current = Sim(slot, profile), Ruim(slot, profile), Ruim(slot, profile)
            b.register(slot, sim)
            b.register(slot, old)
            row = b.data[slot]
            row.update(mCImsi='old', mCMccmnc='old', mGImsi='keep', mGMccmnc='keep', mRecordFlag=122)
            b.mark_loaded(slot)
            b.register(slot, current)
            if code is self.new:
                self.assertFalse(row['mCImsi'] or row['mCMccmnc'])
                self.assertEqual(row['mRecordFlag'], 58)
                self.assertEqual(row['mGImsi'], 'keep')
                self.assertFalse(b.fields['mCarrierPolicyUpdated'][slot])
            b.start(slot, [('path', 'file')], [True])
            b.destroy(slot, old)
            b.execute('ruim_updateCarrierFile', {1:old, 2:slot, 3:4, 4:'old'})
            b.execute('ruim_getCdmaGsmImsiFail', {4:old})
            self.assertEqual(b.count[slot], int(code is self.new))
            self.assertEqual('single' in b.mode[slot], code is self.old)
            self.assertEqual(b.updates, [] if code is self.new else [(slot,4,'old'),(slot,4,'synthetic')])
            b.execute('ruim_updateCarrierFile', {1:current, 2:slot, 3:4, 4:'new'})
            self.assertEqual(b.updates[-1], (slot,4,'new'))

    def test_profile_change_in_both_orders(self):
        for slot, first in product((0,1), (0,1)):
            b = Card(self.new)
            a, c = object(), object()
            old = [Sim(slot,a), Ruim(slot,a)]
            new = [Sim(slot,c), Ruim(slot,c)]
            for record in old: b.register(slot,record)
            b.mark_loaded(slot)
            b.data[slot].update(mCImsi='old', mCMccmnc='old', mGImsi='old', mGMccmnc='old')
            b.register(slot,new[first])
            self.assertEqual(b.cleaned, [slot])
            self.assertFalse(b.data[slot]['mGImsi'] or b.data[slot]['mCImsi'])
            b.update(old[0])
            b.execute('ruim_updateCarrierFile',{1:old[1],2:slot,3:4,4:'late'})
            self.assertFalse(b.updates)
            b.register(slot,new[1-first])
            b.start(slot, [('path','file')], [True])
            for record in old: b.destroy(slot,record)
            self.assertEqual(b.count[slot], 1)
            self.assertEqual(b.cleaned, [slot])
            self.assertIs(b.fields['mSimRecords'][slot], new[0])
            self.assertIs(b.fields['mRuimRecords'][slot], new[1])
            b.dispatch(new[0], True)
            self.assertEqual(b.completed,[slot])

    def test_same_profile_still_live_record_can_resume(self):
        for slot, kind in product((0,1), (Sim,Ruim)):
            b, profile = Card(self.new), object()
            a, c = kind(slot,profile), kind(slot,profile)
            b.register(slot,a)
            b.register(slot,c)
            self.assertFalse(b.invoke('marbleAllowsRecord', [b,slot,a]))
            b.destroy(slot,c)
            self.assertTrue(b.invoke('marbleAllowsRecord', [b,slot,a]))
            if kind is Sim: b.update(a)
            else: b.execute('ruim_updateCarrierFile', {1:a,2:slot,3:4,4:'restored'})
            self.assertTrue(b.updates)

    def test_profile_switch_retains_euicc_cleanup(self):
        for slot, first in product((0,1), (0,1)):
            b, profile = Card(self.new), object()
            b.euicc = True
            old = [Sim(slot,profile),Ruim(slot,profile)]
            for item in old: b.register(slot,item)
            b.register(slot, (Sim,Ruim)[first](slot,object()))
            for item in old: b.destroy(slot,item)
            self.assertEqual(b.removed,[slot])

    def test_async_callback_requires_registered_owner(self):
        for slot in (0,1):
            b, sim = Card(self.new), Sim(slot)
            b.register(slot,sim)
            b.start(slot,[('path','file')],[True])
            event = b.message(sim)
            b.destroy(slot,sim)
            b.dispatch(sim,True,event)
            self.assertFalse(b.attempted_callbacks)
            b.update(sim)
            self.assertTrue(b.updates)

    def test_jar_and_tree(self):
        self.assertEqual(sha256(self.dex).hexdigest(), lifecycle.DEX_TARGET)
        tree = read(IMAGE, lifecycle.TREE)
        self.assertEqual(lifecycle.patch_tree(tree, self.jar), lifecycle.metadata(self.patched))
        for bad in (self.patched, self.jar[:-1], special.patch(self.jar)):
            with self.assertRaises(ValueError): lifecycle.patch(bad)
            with self.assertRaises(ValueError): lifecycle.patch_tree(tree, bad)
        with self.assertRaises(ValueError): lifecycle.patch_tree(tree[:-1], self.jar)
