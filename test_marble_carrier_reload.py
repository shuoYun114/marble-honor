"""从 r56 镜像读取扩展 JAR，用合成卡、策略和事件回放广播与异步结果。"""
from hashlib import sha256
from itertools import product
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import marble_card_lifecycle as base
import marble_carrier_reload as reload
from stage_r50_system import read
from test_marble_card_lifecycle import Card, Ruim, Sim
from test_marble_special_files import methods

IMAGE = Path(__file__).resolve().parent / 'linux-dsu/r56-touch-trial/system.img'
UPDATE = 'com.hihonor.action.UPDATE_CARRIER_INFO'
SERVICE = 'com.hihonor.action.CARRIER_SERVICE_INITED'
SIM_STATE = 'android.intent.action.SIM_STATE_CHANGED'
SUB_STATE = 'com.hihonor.intent.action.ACTION_SUBSCRIPTION_SET_UICC_RESULT'


def disassemble(jar):
    dex, code = methods(jar)
    wanted = re.compile(r'\.HwCarrierConfigCard(?:Manager\$1\.(onReceive)|Manager\.(checkSimMatchInfo|'
                        r'mandatoryInfoCheckPass|reportSpecialFileComplete)|Record\.(getIccid|getMccmnc|'
                        r'getImsi|getSpn|getGid1|getGid2|addSpecialFlag|setSpecialFiles|getSpecialFiles|setSpecialFileValue)):')
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'r56.dex'
        path.write_bytes(dex)
        with subprocess.Popen(['dexdump', '-d', path], stdout=subprocess.PIPE, text=True, errors='replace') as p:
            body = None
            for line in p.stdout:
                text = line.partition('|')[2].strip().split(' //')[0]
                if text.startswith('['):
                    body = None
                    if match := wanted.search(text):
                        body = code[next(k for k in match.groups() if k)] = {}
                elif body is not None and text:
                    pc, op = text.split(': ', 1)
                    body[int(pc, 16)] = op
        if p.returncode:
            raise AssertionError('反汇编失败')
    return dex, code


def rule(mask=0x47, *files):
    return mask, [['path', name, None] for name in files]


class Policy(Card):
    def __init__(self, code):
        super().__init__(code)
        self.fields.update(mCarrierPolicy=self, GCF_CARD_CDMA_PLMNS=0, MAX_PHONE_COUNT=2)
        self.hint = False
        self.rules = [0, 0]
        self.queries = []
        self.sent = []
        self.published = []
        self.service = []
        self.answers = iter(())
        for slot, card in enumerate(self.data):
            card['mSlotId'] = slot

    def ready(self, slot, dual=False):
        sim = Sim(slot)
        self.register(slot, sim)
        row = self.data[slot]
        row.update(mRecordFlag=0x3a, mGImsi='gsm', mGMccmnc='network', mIccid='opaque',
                   mGid1='one', mGid2='two', mSpn='name')
        if dual:
            self.register(slot, Ruim(slot))
            row.update(mCImsi='cdma', mCMccmnc='other')
        return sim

    def broadcast(self, action=UPDATE, **extras):
        intent = dict(action=action, **extras) if action else 0
        self.execute('onReceive', {7: {'this$0': self}, 8: self, 9: intent})

    def match(self, slot):
        self.execute('checkSimMatchInfo', {8: self, 9: slot})

    def invoke(self, name, args):
        if name == 'getAction': return args[0]['action']
        if name == 'getStringExtra': return args[0].get(args[1], 0)
        if name == 'getIntExtra': return args[0].get(args[1], args[2])
        if name.startswith('-$$Nest$sfget'):
            return self.fields[name.removeprefix('-$$Nest$sfget')]
        name = name.removeprefix('-$$Nest$sm').removeprefix('-$$Nest$m')
        if name == 'onHwCarrierConfigServiceInited': self.service.append(args[0]); return
        if name == 'updateCarrierFileAfterCarrierServiceInited': self.service.append('manager'); return
        if name in ('isSimAbsent', 'isSimLocked'): return 1
        if name == 'getDefault': return self
        if name == 'isCDMASimCard': return self.hint
        if name == 'isEmpty': return not args[0]
        if name == 'toHexString': return hex(args[0])
        if name == 'checkParaAndData': return args[1] in (0, 1) and bool(self.fields['mCardRecords'][args[1]])
        if name == 'checkSimMatchInfo': return self.match(args[1])
        if name == 'mandatoryInfoCheckPass': return self.execute(name, {5: self, 6: args[1]})
        if name == 'querySimMatchRule':
            self.queries.append(tuple(args[1:]))
            return self.rules[args[-1]]
        if name == 'getRule': return args[0][0]
        if name == 'getSpecialFiles' and isinstance(args[0], tuple): return args[0][1]
        if name == 'requestSpecialFile': return self.execute(name, dict(enumerate(args, 7)))
        if name == 'loadCarrierFile':
            self.attempts.append(tuple(args))
            if not next(self.answers): return False
            event = self.message(args[0])
            event['data'].update(match_path=args[1], match_file=args[2])
            self.sent.append(event)
            return True
        if name == 'setValue': args[0][2] = args[1]; return
        if name == 'reportSpecialFileComplete':
            self.completed.append(args[1])
            return self.execute(name, {2: self, 3: args[1]})
        if name.startswith('set') and isinstance(args[0], dict) and 'mRecordFlag' not in args[0]:
            args[0][name[3:]] = args[1]
            return
        if name == 'updateSimFileInfo': self.published.append((args[2], args[1])); return
        if name in ('getImsi', 'getMccmnc', 'getIccid', 'getSpn', 'getGid1', 'getGid2', 'getSpecialFiles', 'addSpecialFlag'):
            return self.execute(name, {1: self.data[args[0]-1]})
        if name == 'getRecordFlag': return self.execute(name, {2: self.data[args[0]-1]})
        if name == 'setSpecialFiles': return self.execute(name, {0: self.data[args[0]-1], 1: args[1]})
        if name == 'setSpecialFileValue':
            self.results.append(tuple(args))
            return self.execute(name, {3: self.data[args[0]-1], 4: args[1], 5: args[2], 6: args[3]})
        if name == 'marbleInvalidateBatch': return self.execute(name, dict(enumerate(args, 2)))
        if name == 'marbleInvalidateFiles': return self.execute(name, {2: self.data[args[0]-1]})
        return super().invoke(name, args)

    def execute(self, name, regs, pc=0, stop=None):
        # 沿用 r55 请求、事件 4、结果、记录归属的执行器。以下片段还用到整型位运算和 Intent。
        if name not in ('onReceive', 'mandatoryInfoCheckPass', 'checkSimMatchInfo', 'isCDMAValid'):
            return super().execute(name, regs, pc, stop)
        body = self.code[name]
        following = dict(zip(body, list(body)[1:]))
        for _ in range(512):
            if pc == stop: return
            op, _, arg = body[pc].partition(' ')
            pc = following.get(pc)
            r = [int(x) for x in re.findall(r'\bv(\d+)\b', arg)]
            if op.startswith('invoke-'):
                value = self.invoke(arg.split(';.')[1].split(':')[0], [regs[i] for i in r])
            elif op.startswith('move-result'): regs[r[0]] = value
            elif op in ('move', 'move-object'): regs[r[0]] = regs[r[1]]
            elif op.startswith('sget'): regs[r[0]] = self.fields[arg.split(';.')[1].split(':')[0]]
            elif op.startswith('iget'): regs[r[0]] = self.field(regs[r[1]], arg.split(';.')[1].split(':')[0])
            elif op.startswith('aget'): regs[r[0]] = regs[r[1]][regs[r[2]]]
            elif op.startswith('aput'): regs[r[1]][regs[r[2]]] = regs[r[0]]
            elif op == 'new-instance': regs[r[0]] = {} if 'SimFileInfo;' in arg else 'builder'
            elif op == 'instance-of': regs[r[0]] = isinstance(regs[r[1]], self.types[arg.split('/')[-1][:-1]])
            elif op == 'const-string': regs[r[0]] = arg.split('"')[1]
            elif op in ('const/4', 'const/16'): regs[r[0]] = int(arg.split()[-1])
            elif op == 'add-int/lit8': regs[r[0]] = regs[r[1]] + int(arg.split()[-1])
            elif op == 'and-int/lit8': regs[r[0]] = regs[r[1]] & int(arg.split()[-1])
            elif op == 'not-int': regs[r[0]] = ~regs[r[1]]
            elif op == 'and-int': regs[r[0]] = regs[r[1]] & regs[r[2]]
            elif op == 'and-int/2addr': regs[r[0]] &= regs[r[1]]
            elif op == 'or-int/2addr': regs[r[0]] |= regs[r[1]]
            elif op in ('goto', 'goto/16'): pc = int(arg, 16)
            elif op == 'if-ge':
                if regs[r[0]] >= regs[r[1]]: pc = int(arg.split()[-1], 16)
            elif op in ('if-eq', 'if-ne', 'if-eqz', 'if-nez'):
                equal = regs[r[0]] == (0 if op.endswith('z') else regs[r[1]])
                if equal == op.startswith('if-eq'): pc = int(arg.split()[-1], 16)
            elif op == 'return': return regs[r[0]]
            elif op == 'return-void': return
            elif op != 'nop': raise AssertionError((name, op, arg))
        raise AssertionError('循环没有结束')


class ReloadTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jar = read(IMAGE, base.PATH)
        cls.source, cls.old = disassemble(cls.jar)
        cls.patched = reload.patch(cls.jar)
        cls.output, cls.new = disassemble(cls.patched)

    def reload_case(self, code, slot, done):
        b = Policy(code)
        sim = b.ready(slot)
        b.rules[slot] = rule(0x47, 'file')
        b.answers = iter([True, True])
        b.match(slot)
        old = b.sent[0]
        if done: b.dispatch(sim, True, old)
        self.assertEqual((b.state[slot], b.count[slot]), (2, 0) if done else (1, 1))
        b.rules[slot] = rule(0x47, 'file')
        b.broadcast()
        self.assertEqual(len(b.queries), 2)
        return b, sim, old

    def test_reload_requests_again(self):
        for slot, done in product((0, 1), (False, True)):
            with self.subTest(slot=slot, done=done):
                b, sim, old = self.reload_case(self.new, slot, done)
                self.assertEqual(len(b.sent), 2, '更新策略后未重新下发特殊文件请求')
                self.assertEqual((b.state[slot], b.count[slot]), (1, 1))
                self.assertFalse(b.data[slot]['mRecordFlag'] & 0x40)
                self.assertEqual(len(b.published), int(done))
                b.dispatch(sim, True, old)
                self.assertEqual(b.count[slot], 1)
                self.assertIsNone(b.rules[slot][1][0][2])
                b.dispatch(sim, True, b.sent[-1])
                self.assertEqual(b.completed, [slot] * (1 + done))
                self.assertIs(b.published[-1][1]['SpecialFiles'], b.rules[slot][1])
                self.assertEqual(b.rules[slot][1][0][2], b'synthetic'.hex())

    def test_r56_stale_batch(self):
        for done in (False, True):
            b, sim, old = self.reload_case(self.old, 0, done)
            self.assertEqual(len(b.sent), 1)
            if not done: b.dispatch(sim, True, old)
            self.assertIsNot(b.published[-1][1]['SpecialFiles'], b.rules[0][1])
            self.assertEqual(b.published[-1][1]['SpecialFiles'][0][2], b'synthetic'.hex())

    def test_invalidate_even_without_new_request(self):
        for slot, scenario in product((0, 1), ('ordinary', 'missing', 'none', 'incomplete', 'unavailable')):
            with self.subTest(slot=slot, scenario=scenario):
                b = Policy(self.new)
                sim = b.ready(slot, dual=True)
                b.rules[slot] = rule(0x47, 'file', 'other')
                b.answers = iter([True, True])
                b.match(slot)
                old = b.data[slot]['mSpecialFiles']
                pending = sim['marblePending']
                self.assertEqual(len(pending), 2)
                card = b.data[slot]
                card['mRecordFlag'] = 0x17a
                b.rules[slot] = rule(0x3f)
                if scenario == 'missing': b.rules[slot] = 0
                if scenario == 'none': b.rules[slot] = rule(0)
                if scenario == 'incomplete': card['mCImsi'] = 0
                if scenario == 'unavailable': b.fields['mCarrierPolicy'] = 0
                preserved = {k: v for k, v in card.items() if k not in ('mRecordFlag', 'mSpecialFiles', 'marbleHintMask')}
                b.broadcast()
                self.assertEqual({key: card[key] for key in preserved}, preserved)
                self.assertIsNot(sim['marblePending'], pending)
                self.assertFalse(sim['marblePending'])
                self.assertEqual((b.count[slot], b.state[slot]), (0, 0))
                self.assertEqual(card['mRecordFlag'], 0x13a)
                self.assertEqual(card['mSpecialFiles'], [])
                self.assertEqual(len(old), 2)
                self.assertEqual(b.mode[slot], {'setGsmCardMode', 'seCDMACardMode'})
                self.assertIs(b.fields['mSimRecords'][slot], sim)
                for i, event in enumerate(b.sent): b.dispatch(sim, i == 0, event)
                self.assertFalse(b.attempted_callbacks)
                self.assertEqual(len(b.published), int(scenario == 'ordinary'))
                if scenario == 'ordinary':
                    self.assertEqual(b.published[0], (slot, dict(Imsi='cdma', MccMnc='other', Iccid='opaque',
                                                                 Spn='name', Gid1='one', Gid2='two')))

    def test_two_slots_repeated_update_partial_submission(self):
        b = Policy(self.new)
        a, c = b.ready(0), b.ready(1, dual=True)
        b.rules = [rule(0x47, 'file'), rule(0x47, 'file')]
        b.answers = iter([True, True, True, True, True, False, True, True])
        for _ in range(2): b.broadcast()
        stale = list(b.sent)
        b.rules = [rule(0x47, 'file', 'bad', 'other'), rule(0x47, 'file')]
        b.broadcast()
        self.assertEqual(b.queries[-2:], [('network', 'opaque', 'gsm', 0), ('other', 'opaque', 'cdma', 1)])
        self.assertEqual(b.attempts[-4:], [(a, 'path', 'file'), (a, 'path', 'bad'),
                                           (a, 'path', 'other'), (c, 'path', 'file')])
        for i, event in enumerate(stale): b.dispatch((a, c)[i % 2], i < 2, event)
        self.assertFalse(b.attempted_callbacks)
        self.assertEqual(b.count, [2, 1])
        first, second, peer = b.sent[-3:]
        b.dispatch(a, False, second)
        b.dispatch(a, True, second)
        self.assertEqual(b.count, [1, 1])
        self.assertFalse(b.published)
        b.dispatch(c, True, peer)
        self.assertEqual(b.completed, [1])
        self.assertEqual(b.state, [1, 2])
        self.assertFalse(b.data[0]['mRecordFlag'] & 0x40)
        self.assertTrue(b.data[1]['mRecordFlag'] & 0x40)
        b.dispatch(a, True, first)
        self.assertEqual(b.completed, [1, 0])
        self.assertEqual(b.count, [0, 0])
        self.assertEqual([s for s, _ in b.published], [1, 0])
        for slot, info in b.published: self.assertIs(info['SpecialFiles'], b.rules[slot][1])

    def test_card_hint_keeps_only_previously_ready_gsm(self):
        # r51 在 CDMA 卡型提示与实际记录冲突时需要原始标志 0x7a。清旧完成位不能阻断这个分支。
        for reset in ('resetRecords', 'marbleResetGsm', 'marbleResetCdma'):
            b = Policy(self.new)
            sim = b.ready(0)
            b.hint = True
            b.rules[0] = rule(0x47, 'file')
            b.broadcast()
            self.assertFalse(b.queries)  # 仅有 0x3a，未曾就绪
            b.data[0]['mRecordFlag'] = 0x7a
            b.mark_loaded(0)
            b.answers = iter([True, True])
            b.broadcast()
            b.broadcast()
            self.assertEqual(b.queries, [('network', 'opaque', 'gsm', 0)] * 2)
            self.assertEqual(len(b.sent), 2)
            self.assertEqual(b.data[0]['mRecordFlag'], 0x3a)
            self.assertEqual(b.invoke('getRecordFlag', [1]), 0x3f)
            b.dispatch(sim, False, b.sent[0])
            self.assertFalse(b.published)
            b.dispatch(sim, True, b.sent[1])
            self.assertEqual(b.published[0][1]['Imsi'], 'gsm')
            b.execute(reset, {2: b.data[0]})
            b.data[0].update(mHasGsmMode=1, mRecordFlag=0x3a, mGImsi='new', mGMccmnc='new', mIccid='new')
            self.assertEqual(b.invoke('getRecordFlag', [1]), 0x3a)

    def test_card_selection_keeps_r56_guards(self):
        old, new = Policy(self.old), Policy(self.new)
        for b in (old, new):
            b.hint = True
            b.ready(0)
        for flags in range(256):
            old.data[0]['mRecordFlag'] = flags
            new.data[0].update(mRecordFlag=flags, marbleHintMask=0)
            before = old.invoke('isCDMAValid', [old.data[0]])
            self.assertEqual(before, flags != 0x7a)
            self.assertEqual(new.invoke('isCDMAValid', [new.data[0]]), before)
            new.invoke('marbleInvalidateBatch', [new, 0])
            self.assertEqual(new.invoke('isCDMAValid', [new.data[0]]), before)
            self.assertEqual(new.data[0]['mRecordFlag'], flags & ~0x40)
        for change in (dict(mHasCDMAMode=1), dict(mIsSingleModeCdmaCard=1), dict(mIsCDMAValid=1),
                       dict(mHasGsmMode=0), dict(mCImsi='cdma'), dict(mCMccmnc='other'),
                       dict(mIccid=0), dict(mGMccmnc=0), dict(mGImsi=0)):
            row = dict(new.data[0], mRecordFlag=0x3a, marbleHintMask=0x40, **change)
            self.assertTrue(new.invoke('isCDMAValid', [row]), change)

    def test_no_sim_and_submission_failure(self):
        for code in (self.old, self.new):
            b = Policy(code)
            b.broadcast()
            self.assertFalse(b.queries or b.sent)
            b.register(0, Ruim(0))
            b.data[0].update(mRecordFlag=2, mCImsi='cdma', mCMccmnc='other', mIccid='opaque')
            b.ready(1)
            b.rules = [rule(0x47, 'file'), rule(0x47, 'file')]
            b.answers = iter([False])
            b.broadcast()
            self.assertEqual(len(b.attempts), 1)
            self.assertFalse(b.sent)
            self.assertEqual(b.state, [2, 2])
            self.assertEqual([slot for slot, _ in b.published], [0, 1])
            self.assertFalse(b.fields['mSimRecords'][0])
        b = Policy(self.new)
        b.fields['mCardRecords'][0] = 0
        b.ready(1)
        b.rules[1] = rule(7)
        b.broadcast()
        self.assertEqual([slot for slot, _ in b.published], [1])

    def test_unrelated_broadcasts(self):
        for action, extras in [(None, {}), ('unknown', {}), (SERVICE, {}),
                               (SIM_STATE, {'ss': 'READY'}), (SIM_STATE, {'ss': 'ABSENT'}),
                               (SUB_STATE, {'newSubState': 1}), (SUB_STATE, {'newSubState': 0})]:
            outputs = []
            for code in (self.old, self.new):
                b = Policy(code)
                sim = b.ready(1)
                b.rules[1] = rule(0x47, 'file')
                b.answers = iter([True])
                b.match(1)
                pending = sim['marblePending']
                b.broadcast(action, phone=1, operationResult=0, **extras)
                self.assertIs(sim['marblePending'], pending)
                service = [entry.slot if isinstance(entry, Sim) else entry for entry in b.service]
                outputs.append((b.count, b.state, b.cleaned, b.removed, b.queries, service,
                                b.fields['mCarrierPolicyRule'], b.data[1]['mRecordFlag']))
            self.assertEqual(*outputs)

    def test_dex_scope(self):
        self.assertEqual(set(self.new) - set(self.old), {'marbleInvalidateBatch', 'marbleInvalidateFiles'})
        self.assertEqual({m for m in self.old if self.old[m] != self.new[m]},
                         {'onReceive', 'isCDMAValid', 'resetRecords', 'marbleResetGsm', 'marbleResetCdma'})
        receiver = self.new['onReceive']
        self.assertIn(UPDATE, receiver[0x13b])
        self.assertIn('invoke-virtual {v3, v0}', receiver[0x161])
        self.assertIn('marbleInvalidateBatch:(I)V', receiver[0x161])
        self.assertEqual(receiver[0x164], self.old['onReceive'][0x161])
        self.assertIn('-$$Nest$mcheckSimMatchInfo', receiver[0x164])
        self.assertEqual(sum('marbleInvalidateBatch:' in op for op in receiver.values()), 1)
        self.assertIn('marbleStartBatch:', ' '.join(self.new['marbleInvalidateBatch'].values()))
        self.assertEqual(self.new['events'][4], 0x1e)

    def test_jar_tree_and_source_pins(self):
        tree = read(IMAGE, base.TREE)
        target = reload.patch_tree(tree, self.jar)
        self.assertEqual(target, base.metadata(self.patched))
        for data, digest in [(self.jar, reload.SOURCE), (tree, reload.TREE_SOURCE), (self.source, reload.DEX_SOURCE),
                             (self.patched, reload.TARGET), (target, reload.TREE_TARGET), (self.output, reload.DEX_TARGET)]:
            self.assertEqual(sha256(data).hexdigest(), digest)
        for invalid in (self.patched, self.jar[:-1]):
            with self.assertRaises(ValueError): reload.patch(invalid)
            with self.assertRaises(ValueError): reload.patch_tree(tree, invalid)
        with self.assertRaises(ValueError): reload.patch_tree(target, self.jar)
        with self.assertRaises(ValueError): reload.patch_tree(tree[:-1], self.jar)
        with patch.dict(reload.PINS, {reload.HERE / 'Manager.smali': '0' * 64}):
            with self.assertRaises(ValueError): reload.patch(self.jar)
