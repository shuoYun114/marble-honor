"""按 r58 实际 RilHandler 指令和异常表回放双槽断连，代理及待处理请求为合成数据。"""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from zipfile import ZipFile

import marble_radio_death as patcher
from marble_phone_metadata import radio
from r47_sim import metadata
from test_marble_phone_metadata import classes, disassemble
from test_marble_radio_binding import Slot as Registration, STARTS, extract
from test_marble_ims_startup import SlotReplay, FAULTS, CALCULATE
from test_marble_telephony_recovery import methods
from preflight_r58 import RELEASE, WORK
from stage_r50_system import read

IMAGE = WORK / (RELEASE + '-trial/system.img')
HANDLER = 'RIL$RilHandler.handleMessage'
RESET = 'RIL.resetProxyAndRequestList'
HIDL, AIDL = 6, 7
RECIPIENT = 'RIL$BinderServiceDeathRecipient.'
DEATH = RECIPIENT + 'binderDied'
WITH_BINDER = DEATH + '(IBinder)'
LINK, UNLINK = RECIPIENT + 'linkToDeath', RECIPIENT + 'unlinkToDeath'


def decode(jar):
    with TemporaryDirectory() as tmp, ZipFile(BytesIO(jar)) as z:
        path = Path(tmp) / 'classes.dex'
        path.write_bytes(z.read(path.name))
        code, catches = {}, {}
        current = None
        with subprocess.Popen(['dexdump', '-d', path], stdout=subprocess.PIPE) as proc:
            for raw in proc.stdout:
                if b'|[' in raw and (m := re.match(rb'^[a-f0-9]+: +\|\[[a-f0-9]+\] ([^:]+):', raw)):
                    key = m[1].decode(errors='replace').removeprefix('com.android.internal.telephony.')
                    if key == DEATH and b':(Landroid/os/IBinder;)V' in raw:
                        key = WITH_BINDER
                    current = key if key in (HANDLER, RESET, DEATH, WITH_BINDER, LINK, UNLINK) else None
                    if current:
                        assert current not in code
                        code[current], catches[current] = {}, []
                elif current:
                    line = raw.decode(errors='replace').strip()
                    if '|' in line:
                        pc, op = line.split('|', 1)[1].split(': ', 1)
                        code[current][int(pc, 16)] = op.split(' //')[0]
                    elif m := re.fullmatch(r'0x(\w+) - 0x(\w+)', line):
                        lo, hi = (int(x, 16) for x in m.groups())
                    elif m := re.fullmatch(r'<any> -> 0x(\w+)', line):
                        catches[current].append((lo, hi, int(m[1], 16)))
        assert proc.returncode == 0 and {HANDLER, RESET, DEATH, LINK, UNLINK} <= code.keys()
        return code, catches


class Slot:
    def __init__(self, extracted, slot):
        self.code, self.catches = extracted
        self.slot = slot
        self.mServiceCookies = [SimpleNamespace(value=(1 << 36) + 10 * slot + i) for i in range(9)]
        self.mServiceProxies = [object() for i in range(9)]
        self.mRadioProxy = object()
        self.mRilHandler = SimpleNamespace()
        setattr(self.mRilHandler, 'this$0', self)
        self.mIsRadioProxyInitialized = 1
        self.locks, self.queue, self.resets = [], [], []
        self.requests = ['sim', 'sms']
        self.replace = self.die_during_reset = self.fail = None
        self.recipient = SimpleNamespace(mService=3, mBinder=0, mLinkedFlags=0)
        setattr(self.recipient, 'this$0', self)
        self.unlinked = []

    def message(self, service):
        return SimpleNamespace(what=AIDL if service else HIDL, arg1=service,
                               obj=self.mServiceCookies[service].value)

    def dispatch(self, message):
        self.run(HANDLER, {8: self.mRilHandler, 9: message})
        assert not self.locks

    def link(self, binder):
        self.run(LINK, {3: self.recipient, 4: binder})

    def died(self, who):
        # r58 BinderProxy.sendDeathNotice 调用带 IBinder 的方法。缺省方法直接转到无参重载。
        if WITH_BINDER in self.code:
            self.run(WITH_BINDER, {1: self.recipient, 2: who})
        else:
            self.run(DEATH, {5: self.recipient})
        assert not self.locks

    def invoke(self, name, args):
        if name == 'binderDied':
            assert args == [self.recipient] and self.locks == [self.recipient]
            return self.run(DEATH, {5: self.recipient})
        if name == 'linkToDeath':
            assert args[1] is self.recipient and self.locks[-1] is self.recipient
            return
        if name == 'unlinkToDeath':
            if len(args) == 1:
                return self.run(UNLINK, {3: self.recipient})
            assert self.locks[-1] is self.recipient
            self.unlinked.append(args[0])
            return True
        if name == 'valueOf': return args[0]
        if name == 'obtainMessage':
            assert args[0] is self.mRilHandler
            return SimpleNamespace(what=args[1], arg1=args[2], obj=args[4])
        if name == 'sendMessageAtFrontOfQueue':
            if self.fail == 'send': raise RuntimeError('send')
            self.queue.insert(0, args[1])
            return True
        if name == 'longValue': return args[0]
        if name == 'get':
            if len(args) == 2: return args[0][args[1]]
            if self.fail == 'cookie' and self.locks: raise RuntimeError('cookie')
            return args[0].value
        if name == 'incrementAndGet':
            assert self.locks[-1] is self or self.locks[-1] is self.recipient
            args[0].value += 1
            return args[0].value
        if name == '-$$Nest$mresetProxyAndRequestList':
            assert args[0] is self and not self.mIsRadioProxyInitialized
            self.resets.append(args[1])
            return self.run(RESET, {6: self, 7: args[1]})
        if name == 'clearRequestList':
            assert self.locks[-1] is self
            if self.fail == 'clear': raise RuntimeError('clear')
            self.requests.clear()
        elif name in ('getRadioProxy', 'getRadioServiceProxy'):
            assert self.locks[-1] is self
            self.mIsRadioProxyInitialized = 1
            if self.die_during_reset is not None and args[-1] == self.die_during_reset:
                self.queue.insert(0, self.message(self.die_during_reset))
                self.die_during_reset = None
        elif name == 'removeMessages':
            assert args[0] is self.mRilHandler
            self.queue[:] = [msg for msg in self.queue if msg.what != args[1]]
        elif name in ('<init>', 'append', 'toString', '-$$Nest$smserviceToString', 'serviceToString'):
            return 'log'
        elif name not in ('riljLog', 'riljLoge', 'resetHnCommonRadioServiceProxy', 'getHnCommonRadioServiceProxy',
                           'clear', 'setRadioState', 'resetSerial'):
            raise AssertionError(name)

    def run(self, method, regs):
        ops = self.code[method]
        following = dict(zip(ops, list(ops)[1:]))
        pc, depth = 0, len(self.locks)
        for _ in range(640):
            op, _, arg = ops[pc].partition(' ')
            r = [int(n) for n in re.findall(r'\bv(\d+)\b', arg)]
            nxt = following.get(pc)
            if op == 'return-void':
                assert len(self.locks) == depth
                return
            if op.startswith('invoke-'):
                try:
                    result = self.invoke(arg.split(';.')[1].split(':')[0], [regs.get(i) for i in r])
                except RuntimeError as exc:
                    handlers = [target for lo, hi, target in self.catches[method] if lo <= pc < hi]
                    if not handlers: raise
                    nxt, = handlers
                    result = exc
            elif op.startswith('move-result') or op == 'move-exception': regs[r[0]] = result
            elif op.startswith('move'): regs[r[0]] = regs[r[1]]
            elif op.startswith('iget'): regs[r[0]] = getattr(regs[r[1]], arg.split(';.')[1].split(':')[0])
            elif op.startswith('iput'): setattr(regs[r[1]], arg.split(';.')[1].split(':')[0], regs[r[0]])
            elif op in ('const/4', 'const/16', 'const-wide/16'): regs[r[0]] = int(arg.split()[-1])
            elif op == 'long-to-int': regs[r[0]] = (regs[r[1]] + 2**31) % 2**32 - 2**31
            elif op in ('const-string', 'const-string/jumbo', 'new-instance'): regs[r[0]] = arg
            elif op == 'monitor-enter':
                # 重绑可由 RIL 锁进入 recipient 锁，断连回调不能反向取锁。
                assert not (regs[r[0]] is self and self.recipient in self.locks)
                self.locks.append(regs[r[0]])
            elif op == 'monitor-exit': assert self.locks.pop() is regs[r[0]]
            elif op == 'throw': raise regs[r[0]]
            elif op == 'add-int/lit8': regs[r[0]] = regs[r[1]] + int(arg.split()[-1])
            elif op == 'cmp-long':
                regs[r[0]] = (regs[r[1]] > regs[r[2]]) - (regs[r[1]] < regs[r[2]])
                # 另一线程拿到同槽 RIL 锁，更新连接编号并提交新请求。
                if self.replace is not None and self not in self.locks:
                    self.mServiceCookies[self.replace].value += 1 << 32
                    self.requests[:] = ['new request']
                    self.replace = None
            elif op.startswith('goto'): nxt = int(arg, 16)
            elif op.startswith('if-'):
                a, b = regs[r[0]], 0 if op.endswith('z') else regs[r[1]]
                if (a > b if op == 'if-gt' else (a == b) == op.startswith('if-eq')):
                    nxt = int(arg.split()[-1], 16)
            elif op not in ('check-cast', 'nop'): raise AssertionError((pc, ops[pc]))
            pc = nxt
        raise AssertionError(method)


class DeathTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = read(IMAGE, radio.PATH)
        cls.jar = patcher.patch(cls.source)
        cls.extracted = decode(cls.jar)

    def test_late_binder_death_does_not_take_new_cookie(self):
        for slot in (0, 1):
            with self.subTest(slot=slot):
                s = Slot(self.extracted, slot)
                old, current = object(), object()
                s.link(old)
                s.link(current)
                s.died(old)
                self.assertIs(s.recipient.mBinder, current, '旧 Binder 的断连注销了新监听')
                self.assertFalse(s.queue or s.unlinked)
                s.died(current)
                self.assertEqual(s.queue, [s.message(3)])
                self.assertEqual(s.unlinked, [current])
                s.died(current)
                self.assertEqual(len(s.queue), 1)
                s.dispatch(s.queue.pop())
                self.assertEqual(s.resets, [3])

    def test_callback_failure_unlocks_recipient(self):
        s = Slot(self.extracted, 0)
        old, current = object(), object()
        s.link(old)
        s.fail = 'send'
        with self.assertRaisesRegex(RuntimeError, 'send'):
            s.died(old)
        self.assertFalse(s.locks)
        s.link(current)
        s.died(old)
        self.assertIs(s.recipient.mBinder, current)

    def test_replaced_while_reset_waits_for_lock(self):
        for slot in (0, 1):
            for service in (0, 3, 5):
                with self.subTest(slot=slot, service=service):
                    s = Slot(self.extracted, slot)
                    msg = s.message(service)
                    s.replace = service
                    s.dispatch(msg)
                    self.assertFalse(s.resets, '过期断连重置了新连接')
                    self.assertEqual(s.requests, ['new request'])
                    self.assertTrue(s.mIsRadioProxyInitialized)

    def test_new_death_queued_while_rebinding(self):
        for slot in (0, 1):
            for next_service in (3, 5):
                with self.subTest(slot=slot, next_service=next_service):
                    s = Slot(self.extracted, slot)
                    s.die_during_reset = next_service
                    s.dispatch(s.message(3))
                    self.assertEqual(s.queue, [s.message(next_service)], '新连接断连通知被旧任务删除')
                    s.dispatch(s.queue.pop())
                    self.assertEqual(s.resets, [3, next_service])

    def test_throw_releases_all_monitors(self):
        for service in (0, 3, 5):
            for failure in ('clear', 'cookie'):
                s = Slot(self.extracted, 0)
                s.fail = failure
                with self.assertRaisesRegex(RuntimeError, failure):
                    s.dispatch(s.message(service))
                self.assertFalse(s.locks)
                if failure == 'cookie':
                    self.assertTrue(s.mIsRadioProxyInitialized)
                    self.assertFalse(s.resets)
                s.fail = None
                s.dispatch(s.message(service))
                self.assertTrue(s.mIsRadioProxyInitialized)

    def test_duplicates_and_other_slot(self):
        a, b = (Slot(self.extracted, i) for i in (0, 1))
        original = a.message(3)
        a.queue.extend([a.message(5), original, a.message(0)])
        a.dispatch(original)
        for msg in a.queue:
            a.dispatch(msg)
        self.assertEqual(a.resets, [3, 0])
        self.assertEqual(b.requests, ['sim', 'sms'])
        self.assertTrue(b.mIsRadioProxyInitialized)
        b.dispatch(b.message(5))
        self.assertEqual(b.resets, [5])

    def test_hidl_link_rejected(self):
        code = extract(self.jar)
        for slot in (0, 1):
            for entry in STARTS:
                for retry in STARTS:
                    with self.subTest(slot=slot, entry=entry, retry=retry):
                        s = Registration(slot, code)
                        self.assertEqual(s.bind(entry, 'false'), 'rejected')
                        self.assertFalse(s.callbacks or s.deaths or s.fields['mIsRadioProxyInitialized'])
                        self.assertIsNone((s.fields if entry == 'getRadioProxy' else s.proxy)['mRadioProxy'])
                        s.radio = object()
                        self.assertEqual(s.bind(retry), 'returned')
                        self.assertEqual(s.registered, [s.radio])
                        self.assertEqual(s.callbacks, [(slot, (1 << 35) + 2)])
                        self.assertEqual(s.deaths, [(1 << 35) + 2])
                        self.assertEqual(s.bind(entry), 'returned')
                        self.assertEqual(len(s.callbacks), 1)

    def test_hidl_remote_exception_still_recovers(self):
        code = extract(self.jar)
        for entry in STARTS:
            for fault in ('linkToDeath', 'setResponseFunctions'):
                s = Registration(0, code)
                self.assertEqual(s.bind(entry, fault), 'remote exception')
                self.assertFalse(s.fields['mIsRadioProxyInitialized'])
                self.assertIsNone((s.fields if entry == 'getRadioProxy' else s.proxy)['mRadioProxy'])
                s.radio = object()
                self.assertEqual(s.bind(entry), 'returned')
                self.assertEqual(s.registered, [s.radio])
                self.assertEqual(len(s.callbacks), 1)

    def test_combined_ims_and_icc(self):
        combined = methods(self.jar)
        self.assertEqual(combined[:2], methods(patcher.startup.patch(self.source))[:2])
        for slot in (0, 1):
            for fault in FAULTS:
                with self.subTest(slot=slot, fault=fault):
                    replay = SlotReplay(combined, {slot: fault})
                    replay.run()
                    self.assertEqual(replay.failed, [(slot, fault)])
                    self.assertEqual(replay.current[slot], -1)
                    self.assertEqual(replay.current[1-slot], replay.subs[1-slot])
                    self.assertIn(CALCULATE, replay.changes)

    def test_metadata_and_tree(self):
        before, after = map(classes, (self.source, self.jar))
        self.assertEqual(sha256(after).hexdigest(), patcher.DEX_TARGET)
        old, new = map(disassemble, (before, after))
        self.assertEqual(len(old[1]), 47638)
        self.assertEqual(sum(bool(flags & 0x20) for _, flags in new[1].values()), 2391)
        extra = (b'Lcom/android/internal/telephony/RIL$BinderServiceDeathRecipient;',
                 b'binderDied', b'(Landroid/os/IBinder;)V')
        self.assertEqual(new[1].pop(extra), (1, 2))
        self.assertEqual(old[:2], new[:2])
        tree = read(IMAGE, radio.TREE)
        self.assertEqual(patcher.patch_tree(tree, self.source), metadata(self.jar))
        for bad in (self.source[:-1], self.jar):
            with self.assertRaises(ValueError): patcher.patch(bad)
        with self.assertRaises(ValueError): patcher.patch_tree(tree[:-1], self.source)
        self.assertEqual(decode(self.source)[0][RESET], self.extracted[0][RESET])

    def test_normal_and_stale(self):
        for service in (0, 1, 2, 3, 4, 5, 6, 7):
            s = Slot(self.extracted, 0)
            msg = s.message(service)
            s.dispatch(msg)
            self.assertEqual(s.requests, [])
            s.requests.append('next')
            s.dispatch(msg)
            self.assertEqual(s.resets, [service])
            self.assertEqual(s.requests, ['next'])
            self.assertTrue(s.mIsRadioProxyInitialized)
