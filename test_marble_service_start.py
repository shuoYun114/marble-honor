"""只回放初始化派发与失败重试。Android 消息队列和慢 JNI 调用均为合成桩。"""
from collections import deque
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

import marble_service_start as service

IMPL = 'HwKeystoreServiceImpl'
INIT = IMPL + '.startService'
CREATE = 'HwUniKeystoreService.onCreate'
START = 'HwUniKeystoreService.a'
RETRY = IMPL + '$a.run'
TASK = 'MarbleServiceStart'
TARGETS = {CREATE, START, INIT, RETRY, IMPL + '.<init>', IMPL + '$a.<init>',
           IMPL + '.a', IMPL + '.c', IMPL + '.m', IMPL + '.o',
           TASK + '.<init>', TASK + '.submit', TASK + '.run'}


def methods(data):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'classes.dex'
        path.write_bytes(data)
        lines = subprocess.check_output(['dexdump', '-d', path], text=True).splitlines()
    code, current = {}, None
    for line in lines:
        line = line.strip()
        if line.startswith('registers '): registers = int(line.split()[-1])
        elif line.startswith('ins '): params = int(line.split()[-1])
        elif '|[' in line:
            key = line.split('] ')[1].split(':')[0].removeprefix('com.hihonor.securityserver.')
            current = key if key in TARGETS else None
            if current:
                assert current not in code
                code[current] = registers - params, {}, []
        elif current and '|' in line:
            addr, op = line.split('|')[1].split(': ', 1)
            code[current][1][int(addr, 16)] = op.split(' //')[0]
        elif current and (match := re.fullmatch(r'0x(\w+) - 0x(\w+)', line)):
            bounds = tuple(int(x, 16) for x in match.groups())
        elif current and (match := re.fullmatch(r'(\S+) -> 0x(\w+)', line)):
            code[current][2].append((*bounds, match[1], int(match[2], 16)))
    return code


class Replay:
    def __init__(self, code, failures=0, user=0):
        self.code, self.failures, self.user = code, failures, user
        self.fields = {'currentRetryTimes': 0, 'isLibraryLoaded': 1}
        self.thread = 'main'
        self.queue, self.calls, self.events, self.delays = deque(), [], [], []
        self.worker, self.accept = 'worker', True
        self.fault, self.reject_retry = None, False
        self.now = 0

    def run(self):
        self.execute(CREATE, [{}])
        while self.queue:
            delay, self.thread, job = self.queue.popleft()
            self.now += delay
            self.execute(job['type'] + '.run', [job])
            assert len(self.calls) <= 4
        return self

    def invoke(self, name, args):
        if name in self.code:
            return self.execute(name, args)
        if name == 'Handler.<init>': args[0]['thread'] = self.thread
        elif name == 'HandlerThread.getLooper': return self.worker
        elif name == IMPL + '$d.<init>': args[0]['thread'] = args[2]
        elif name in ('Handler.post', 'Handler.postDelayed'):
            delay = args[2] if len(args) > 2 else 0
            if not self.accept or (delay and self.reject_retry): return 0
            self.queue.append((delay, args[0]['thread'], args[1]))
            self.delays.append(delay)
            return 1
        elif name == IMPL + '.serviceStartJNI':
            self.calls.append((self.thread, self.now))
            self.now += 10000  # 模拟慢返回，不等待真实时间。
            if self.fault and len(self.calls) <= self.failures: raise RuntimeError(self.fault)
            return 0 if len(self.calls) <= self.failures else object()
        elif name == 'Throwable.getMessage': return 'synthetic'
        elif name == 'ActivityManagerEx.getCurrentUser': return self.user
        elif name == 'UserHandleEx.myUserId': return 0
        elif name == 'Context.sendBroadcast':
            assert args[2] == 'com.hihonor.permission.ACCESS_HW_ASSETSTORE_SERVICE'
            self.events.append('broadcast')
        elif name in (IMPL + '.registerBroadcastReceiver', IMPL + '.registerUserSwitchObserver',
                      IMPL + '.initAssetForUser'):
            self.events.append(name.split('.')[-1])
        elif name == IMPL + '.storeUdid': return 1
        elif name in ('StringBuilder.toString', 'StringBuilder.append'): return 'log'
        elif name not in ('LogUtil.info', 'LogUtil.error', 'StringBuilder.<init>', 'Date.<init>', 'Thread.start',
                         'Intent.<init>', 'Intent.setAction', 'HandlerThread.<init>', 'Object.<init>', 'Service.onCreate',
                         IMPL + '.initJson', IMPL + '.findOldVersionCert', IMPL + '.loadTrustedCerts',
                         IMPL + '$b.<init>', IMPL + '.getUdid'):
            raise AssertionError(name)

    def execute(self, name, args):
        base, body, catches = self.code[name]
        regs = dict(enumerate(args, base))
        following = dict(zip(body, list(body)[1:]))
        pc = 0
        for _ in range(160):
            op, _, arg = body[pc].partition(' ')
            r = [int(x) for x in re.findall(r'\bv(\d+)\b', arg)]
            nxt = following.get(pc)
            if op.startswith('invoke-'):
                call = arg.split('}, ')[1].split(':')[0].rsplit('/', 1)[-1].replace(';.', '.')
                try:
                    result = self.invoke(call, [regs.get(i) for i in r])
                except RuntimeError as exc:
                    if call != IMPL + '.serviceStartJNI': raise
                    nxt, = [target for lo, hi, kind, target in catches if lo <= pc < hi and kind == exc.args[0]]
                    result = exc
            elif op == 'move-exception': regs[r[0]] = result
            elif op.startswith('return'): return regs[r[0]] if r else None
            elif op.startswith('move-result'): regs[r[0]] = result
            elif op == 'new-instance': regs[r[0]] = {'type': arg.rsplit('/', 1)[-1][:-1]}
            elif op.startswith('const-string'): regs[r[0]] = arg.split('"')[1]
            elif op.startswith('const'): regs[r[0]] = int(arg.split()[-1])
            elif op.startswith(('iget', 'iput', 'sget', 'sput')):
                owner = self.fields if op.startswith('s') else regs[r[1]]
                field = arg.split(';.')[1].split(':')[0]
                if 'get' in op: regs[r[0]] = owner.get(field, 0)
                else: owner[field] = regs[r[0]]
            elif op == 'int-to-long': regs[r[0]] = regs[r[1]]
            elif op == 'add-int/lit8': regs[r[0]] = regs[r[1]] + int(arg.split()[-1])
            elif op == 'add-int/2addr': regs[r[0]] += regs[r[1]]
            elif op == 'mul-long/2addr': regs[r[0]] *= regs[r[1]]
            elif op.startswith('goto'): nxt = int(arg, 16)
            elif op in ('if-eqz', 'if-nez', 'if-eq', 'if-ge'):
                a, b = regs[r[0]], 0 if op.endswith('z') else regs[r[1]]
                if (a >= b if op == 'if-ge' else (a == b) == op.startswith('if-eq')):
                    nxt = int(arg.split()[-1], 16)
            else: raise AssertionError(body[pc])
            pc = nxt
        raise AssertionError(name)


class StartupTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = service.original()
        cls.before = methods(cls.original)
        cls.after = methods(service.candidate(cls.original))

    def test_slow_initial_call_and_retries_leave_main_free(self):
        for failures in range(5):
            with self.subTest(failures=failures):
                run = Replay(self.after, failures).run()
                times = [0, 10500, 21500, 33000][:failures + 1]
                self.assertEqual(run.calls, [('worker', ms) for ms in times])
                self.assertEqual(run.fields['currentRetryTimes'], min(3, failures))
                self.assertEqual(len(run.events), 4 if failures < 4 else 0)

    def test_worker_unavailable_or_rejected(self):
        for worker, accepted in ((0, True), ('worker', False)):
            run = Replay(self.after)
            run.worker, run.accept = worker, accepted
            run.run()
            self.assertFalse(run.calls or run.events or run.delays)

    def test_native_exception_retries(self):
        for fault in ('Ljava/lang/UnsatisfiedLinkError;', 'Ljava/lang/Exception;'):
            for failures in (1, 4):
                with self.subTest(fault=fault, failures=failures):
                    old, new = Replay(self.before, failures), Replay(self.after, failures)
                    old.fault = new.fault = fault
                    old.run()
                    new.run()
                    self.assertEqual(new.calls, [('worker', ms) for _, ms in old.calls])
                    self.assertEqual(new.events, old.events)
                    self.assertEqual(len(new.events), 4 if failures == 1 else 0)

    def test_retry_rejected(self):
        run = Replay(self.after, 1)
        run.reject_retry = True
        run.run()
        self.assertEqual(run.calls, [('worker', 0)])
        self.assertFalse(run.events or run.queue)

    def test_missing_library(self):
        run = Replay(self.after)
        run.fields['isLibraryLoaded'] = 0
        run.run()
        self.assertFalse(run.calls or run.events)
        self.assertEqual(run.fields['currentRetryTimes'], 0)

    def test_only_dispatch_points_change(self):
        self.assertEqual(set(self.after) - set(self.before), {TASK + '.' + n for n in ('submit', '<init>', 'run')})
        for name, (base, ops, catches) in self.before.items():
            new_base, updated, updated_catches = self.after[name]
            self.assertEqual(catches, updated_catches)
            self.assertEqual(base, new_base)
            self.assertEqual(ops.keys(), updated.keys())
            self.assertEqual([pc for pc in ops if ops[pc] != updated[pc]],
                             {START: [0xc], INIT: [0x5d]}.get(name, []))
        for name in (START, INIT):
            rollback = self.after | {name: self.before[name]}
            with self.subTest(rollback=name):
                replay = Replay(rollback, 1).run()
                self.assertEqual(replay.calls[0 if name == START else 1][0], 'main')
        with self.assertRaises(ValueError): service.candidate(self.original[:-1])

    def test_no_early_completion_and_original_order(self):
        for failures in range(5):
            for user in (0, 10):
                old = Replay(self.before, failures, user).run()
                new = Replay(self.after, failures, user).run()
                self.assertEqual(new.events, old.events)
                self.assertEqual([ms for _, ms in new.calls], [ms for _, ms in old.calls])
                self.assertEqual(new.fields['currentRetryTimes'], old.fields['currentRetryTimes'])
                self.assertEqual('broadcast' in new.events, user == 0 and failures < 4)
