"""回放原厂与候选 DEX 的分页指令。设置、时钟、分页应答全为合成数据。"""
from collections import defaultdict
from hashlib import sha256
import operator
from pathlib import Path
import re
import struct
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

import marble_avatar_pages as avatar

REPO = 'AvatarRemoteRepository.'
PAGE = 'AvatarRemoteRepository$a.'
START = REPO + 'g'
SEND = REPO + 'h'
SUCCESS = PAGE + 'onSuccess'
FAIL = PAGE + 'onFail'
BASE = {REPO + key for key in ('<init>', 'a', 'b', 'g', 'h', 'i')} | {PAGE + '<init>', SUCCESS, FAIL}
EXTRA = {REPO + 'marbleBeginPages', PAGE + 'marbleClaimPage'}


def decode(dex):
    methods = {}
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'classes2.dex'
        path.write_bytes(dex)
        current = None
        with subprocess.Popen(['dexdump', '-d', path], stdout=subprocess.PIPE) as proc:
            for raw in proc.stdout:
                if b'|[' in raw and (m := re.match(rb'^[a-f0-9]+: +\|\[([a-f0-9]+)\] ([^:]+):(.*)', raw)):
                    current = m[2].decode(errors='replace').rsplit('.', 2)
                    current = '.'.join(current[-2:])
                    if current not in BASE | EXTRA or (current == SUCCESS and b'AvatarResources;' not in m[3]):
                        current = None
                        continue
                    offset = int(m[1], 16)
                    regs, params = struct.unpack_from('<HH', dex, offset)
                    assert current not in methods
                    ops, handlers = {}, []
                    methods[current] = (regs - params, ops, handlers)
                elif current:
                    line = raw.decode(errors='replace').strip()
                    if '|' in line:
                        addr, op = line.split('|', 1)[1].split(': ', 1)
                        pc = int(addr, 16)
                        op = op.split(' //')[0]
                        if op.startswith('const-wide/32 '):
                            # dexdump 将此处的毫秒值标成 float，直接取原指令里的有符号整数。
                            value, = struct.unpack_from('<i', dex, offset + 18 + 2 * pc)
                            op = op.split('#')[0] + '#int ' + str(value)
                        ops[pc] = op
                    elif m := re.fullmatch(r'0x(\w+) - 0x(\w+)', line):
                        bounds = tuple(int(x, 16) for x in m.groups())
                    elif m := re.fullmatch(r'(\S+) -> 0x(\w+)', line):
                        handlers.append((*bounds, m[1], int(m[2], 16)))
        assert proc.returncode == 0 and BASE <= methods.keys()
    return methods


class Replay:
    def __init__(self, methods, ready=True):
        self.methods = methods
        self.ready, self.now, self.stamp = ready, 1000000, 0
        self.pending, self.pages, self.errors = {}, defaultdict(list), defaultdict(list)
        self.locks, self.writes, self.fault = [], [], None
        self.repo = {}
        self.run(REPO + '<init>', [self.repo])

    def start(self, tag='A', control=True, page=0):
        self.run(REPO + 'i', [self.repo])
        self.run(START, [self.repo, page, tag, control, tag])
        assert not self.locks

    def respond(self, tag, index, total, delay=1000):
        self.now += delay
        cb = self.pending.pop((tag, index))
        self.run(SUCCESS, [cb, (index, total, 1)])
        assert not self.locks
        return cb

    def drain(self, total, delay=1000):
        for _ in range(12):
            if not self.pending:
                return
            self.respond(*next(iter(self.pending)), total, delay)
        raise AssertionError('超出分页请求上限')

    def invoke(self, name, args):
        if name == SEND:
            repo, ids, cb, page, source = args
            assert not self.locks and repo is self.repo and ids == 0
            assert cb['val$callback'] == source and cb['val$avatarPageNum'] == page
            assert (source, page) not in self.pending
            self.pending[source, page] = cb
        elif name in self.methods:
            return self.run(name, args)
        elif name == 's01.a':
            assert not self.locks
            self.pages[args[0]].append((args[2], bool(args[3])))
        elif name == 's01.onFail':
            assert not self.locks
            self.errors[args[0]].append(tuple(args[1:]))
        elif name in ('m31.a', 'm31.b', 'AvatarResources.d'):
            return args[0][('m31.a', 'm31.b', 'AvatarResources.d').index(name)]
        elif name in ('q76$a.a', 'q76.a', 'Context.getContentResolver'):
            return 1
        elif name == 'System.currentTimeMillis':
            return self.now
        elif name.startswith('Settings$System.'):
            assert args[1] == 'avatar_init_time_control'
            if self.fault == name:
                raise RuntimeError(name)
            if name == 'Settings$System.getLong':
                return self.stamp or args[2]
            assert name == 'Settings$System.putLong'
            if self.fault == 'reject':
                return 0
            self.stamp = args[2]
            self.writes.append(self.stamp)
            return 1
        elif name in ('unb.a', 'unb.e'):
            assert args[0] == 'avatar_init_status_judge'
            if name == 'unb.a':
                return self.ready
            self.ready = args[1]
        elif name not in ('Object.<init>', 'sa9.a', 'sa9.d', 'sa9.k', 'bi1.b', 'Integer.valueOf'):
            raise AssertionError(name)

    def run(self, method, args):
        start, ops, catches = self.methods[method]
        reg = dict(enumerate(args, start))
        following = dict(zip(ops, list(ops)[1:] + [None]))
        pc, result = 0, None
        for _ in range(180):
            op, _, arg = ops[pc].partition(' ')
            nxt = following[pc]
            r = [int(x) for x in re.findall(r'\bv(\d+)\b', arg)]
            if op.startswith('invoke-'):
                target = arg.split('}, ')[1].split(':')[0].rsplit('/', 1)[-1].replace(';.', '.')
                try:
                    result = self.invoke(target, [reg.get(n) for n in r])
                except RuntimeError as error:
                    result = error
                    for lo, hi, kind, handler in catches:
                        if lo <= pc < hi and kind in ('Ljava/lang/RuntimeException;', '<any>'):
                            nxt = handler
                            break
                    else:
                        raise
            elif op == 'throw':
                raise reg[r[0]]
            elif op.startswith('move-result') or op == 'move-exception':
                reg[r[0]] = result
            elif op.startswith('move'):
                reg[r[0]] = reg[r[1]]
            elif op.startswith('const-string'):
                reg[r[0]] = arg.split('"')[1]
            elif op in ('sget-object', 'const-class'):
                reg[r[0]] = arg.split(', ')[1]
            elif op.startswith('const'):
                reg[r[0]] = int(arg.split()[-1])
            elif op == 'new-instance':
                reg[r[0]] = {'marbleConsumed': 0}
            elif op.startswith(('iget', 'iput')):
                field = arg.split(';.')[1].split(':')[0]
                if op.startswith('iget'):
                    reg[r[0]] = reg[r[1]][field]
                else:
                    reg[r[1]][field] = reg[r[0]]
            elif op == 'filled-new-array':
                result = [reg[n] for n in r]
            elif op == 'new-array':
                reg[r[0]] = [0] * reg[r[1]]
            elif op == 'cmp-long':
                left, right = reg[r[1]], reg[r[2]]
                reg[r[0]] = (left > right) - (left < right)
            elif op == 'sub-long':
                reg[r[0]] = reg[r[1]] - reg[r[2]]
            elif op in ('add-int/2addr', 'sub-int/2addr'):
                reg[r[0]] += (1 if op.startswith('add') else -1) * reg[r[1]]
            elif op == 'add-int/lit8':
                reg[r[0]] = reg[r[1]] + int(arg.split()[-1])
            elif op == 'monitor-enter':
                self.locks.append(reg[r[0]])
            elif op == 'monitor-exit':
                assert self.locks.pop() is reg[r[0]]
            elif op.startswith('if-'):
                compare = getattr(operator, op[3:5])
                if compare(reg[r[0]], 0 if op.endswith('z') else reg[r[1]]):
                    nxt = int(arg.split()[-1], 16)
            elif op.startswith('goto'):
                nxt = int(arg, 16)
            elif op.startswith('return'):
                return None if op == 'return-void' else reg[r[0]]
            else:
                raise AssertionError((method, pc, ops[pc]))
            pc = nxt
        raise AssertionError(method)


def complete(total):
    return [(page, page + 1 == total) for page in range(total)]


class AvatarPagesTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = avatar.original()
        cls.after = avatar.candidate(cls.source)
        cls.old, cls.new = map(decode, (cls.source, cls.after))

    def test_artifacts_and_unmodified_transport(self):
        self.assertEqual(sha256(self.after).hexdigest(), avatar.DEX_TARGET)
        self.assertEqual(self.new.keys() - self.old.keys(), EXTRA)
        for method in BASE - {START, SUCCESS, FAIL}:
            self.assertEqual(self.new[method], self.old[method], method)
        for data in (self.source[:-1], self.after):
            with self.assertRaises(ValueError):
                avatar.candidate(data)

    def test_self_throttle_and_rollback(self):
        for ready, count in ((True, 2), (False, 3)):
            # 原版续页从 onSuccess 回到 g，需一起恢复这两个方法才能重放原限流路径。
            rollback = self.new | {key: self.old[key] for key in (START, SUCCESS)}
            for methods in (self.old, self.new, rollback):
                replay = Replay(methods, ready)
                replay.start()
                replay.drain(count)
                self.assertEqual(replay.pages['A'], complete(count) if methods is self.new else complete(count)[:-1])
                self.assertFalse(replay.errors)

    def test_valid_lengths_and_slow_responses(self):
        for methods in (self.old, self.new):
            for control, delay in ((False, 1), (True, 60001), (True, 1000)):
                if methods is self.old and control and delay == 1000:
                    continue
                for count in range(1, 6):
                    replay = Replay(methods)
                    replay.start(control=control)
                    replay.drain(count, delay)
                    self.assertEqual(replay.pages['A'], complete(count))
                    self.assertFalse(replay.errors)

    def test_interleaved_initializations(self):
        for methods in (self.old, self.new):
            replay = Replay(methods)
            for tag in 'AB':
                replay.start(tag, False)
            replay.drain(4)
            self.assertEqual(replay.pages['A'], complete(4) if methods is self.new else complete(4)[:-1])
            self.assertEqual(replay.pages['B'], complete(4 if methods is self.new else 3))
            self.assertFalse(replay.errors)

    def test_six_pages_never_commit_incomplete_list(self):
        for methods in (self.old, self.new):
            replay = Replay(methods)
            replay.start(control=False)
            replay.drain(6)
            if methods is self.old:
                self.assertEqual(replay.pages['A'], complete(6)[:-1])
                self.assertFalse(replay.errors)
            else:
                self.assertFalse(replay.pages)
                self.assertEqual(replay.errors['A'], [('100010', 'Avatar page limit exceeded')])

    def test_page_count_must_stay_consistent(self):
        # 两个初始化入口都在 isFinish 时把累积列表传给 initAvatarData。
        for first, changed, index in ((3, 2, 1), (2, 3, 1), (5, 4, 3), (4, 5, 2)):
            with self.subTest(first=first, changed=changed, index=index):
                replay = Replay(self.new)
                replay.start()
                for page in range(index):
                    replay.respond('A', page, first)
                cb = replay.respond('A', index, changed)
                # 迟到的正确响应和失败也不能再次收尾。
                replay.run(SUCCESS, [cb, (index, first, 1)])
                replay.run(FAIL, [cb, 'err', 'offline'])
                self.assertEqual(replay.pages['A'], complete(first)[:index])
                self.assertEqual(replay.errors['A'], [('100010', 'Invalid avatar page')])
                self.assertFalse(replay.pending or replay.locks)

    def test_cannot_start_with_missing_pages(self):
        for index in range(1, 5):
            with self.subTest(index=index):
                replay = Replay(self.new)
                replay.start(page=index)
                replay.drain(index + 1)
                self.assertFalse(replay.pages or replay.pending or replay.writes)
                self.assertEqual(replay.errors['A'], [('100010', 'Invalid avatar page')])

    def test_independent_page_counts(self):
        replay = Replay(self.new)
        for tag in 'AB':
            replay.start(tag, False)
        for tag, index, count in (('A', 0, 3), ('B', 0, 2), ('A', 1, 3), ('B', 1, 2), ('A', 2, 3)):
            replay.respond(tag, index, count)
        self.assertEqual(replay.pages, {'A': complete(3), 'B': complete(2)})
        self.assertFalse(replay.pending or replay.errors)

    def test_invalid_page_and_payload(self):
        for page, data in ((-1, None), (5, None), (0, 0), (0, (0, 1, 0)), (0, (1, 2, 1)), (0, (0, 0, 1))):
            replay = Replay(self.new)
            replay.start(page=page)
            if data is not None:
                replay.run(SUCCESS, [replay.pending.pop(('A', page)), data])
            self.assertFalse(replay.pending or replay.pages or replay.locks)
            self.assertEqual(replay.errors['A'], [('100010', 'Invalid avatar page')])

    def test_initial_window_and_clock_rollback(self):
        for delta, throttled in ((0, True), (60000, True), (60001, False), (-5, False)):
            replay = Replay(self.new)
            replay.stamp = replay.now - delta
            replay.start()
            self.assertEqual(bool(replay.pending), not throttled)
            self.assertEqual(replay.errors['A'], [('100010', 'Avatar initialization throttled')] if throttled else [])
            self.assertEqual(replay.writes, [] if throttled else [replay.now])

    def test_duplicate_and_conflicting_replies(self):
        for success_first in (True, False):
            replay = Replay(self.new)
            replay.start()
            cb = replay.pending.pop(('A', 0))
            replies = [(SUCCESS, [cb, (0, 2, 1)]), (FAIL, [cb, 'err', 'offline'])]
            for method, args in (replies if success_first else replies[::-1]) * 2:
                replay.run(method, args)
            replay.drain(2)
            self.assertEqual(replay.pages['A'], complete(2) if success_first else [])
            self.assertEqual(replay.errors['A'], [] if success_first else [('err', 'offline')])
            self.assertFalse(replay.locks)

    def test_late_response_cannot_rewind_timestamp(self):
        for methods in (self.old, self.new):
            for failed in (True, False):
                replay = Replay(methods)
                earlier = replay.now
                replay.start('A', False)
                replay.now += 5000
                later = replay.now
                replay.start('B', False)
                replay.respond('B', 0, 1)
                self.assertEqual(replay.stamp, later)
                if failed:
                    replay.run(FAIL, [replay.pending.pop(('A', 0)), 'err', 'offline'])
                else:
                    replay.respond('A', 0, 1)
                self.assertEqual(replay.stamp, later if methods is self.new else earlier)

    def test_settings_errors_release_lock(self):
        for fault in ('reject', 'Settings$System.getLong', 'Settings$System.putLong'):
            replay = Replay(self.new)
            replay.fault = fault
            replay.start()
            self.assertFalse(replay.pending or replay.writes or replay.locks)
            self.assertEqual(replay.errors['A'], [('100010', 'Avatar initialization settings unavailable')])
            replay.fault = None
            replay.start('B')
            replay.drain(2)
            self.assertEqual(replay.pages['B'], complete(2))
