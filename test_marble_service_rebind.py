"""从 r57 与候选的 classes6.dex 回放延迟死亡通知，服务、Handler 及 Binder 均为虚构对象。"""
from hashlib import sha256
from io import BytesIO
from itertools import product
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
from zipfile import ZipFile

import marble_service_rebind as rebind
from preflight_r57 import WORK, RELEASE
from stage_r50_system import read

IMAGE = WORK / (RELEASE + '-trial/system.img')
WATCH = 'ServiceWatcherImpl'
CONN = WATCH + '$MyServiceConnection'
TIMER = CONN + '$$ExternalSyntheticLambda1'
SWAP = WATCH + '$$ExternalSyntheticLambda0'
CALLBACK = CONN + '.lambda$onBindingDied$0'
CURRENT = WATCH + '.marbleIsCurrentConnection'
CHANGED = WATCH + '.onServiceChanged'


def methods(jar):
    """由 dexdump 取实际寄存器、跳转地址、方法引用和 catchall 区间。"""
    code = {}
    with ZipFile(BytesIO(jar)) as z, TemporaryDirectory() as tmp:
        dex = Path(tmp) / 'classes6.dex'
        dex.write_bytes(z.read(dex.name))
        with subprocess.Popen(['dexdump', '-d', dex], stdout=subprocess.PIPE) as proc:
            selected = active = False
            for raw in proc.stdout:
                if raw.startswith(b'Class #'):
                    selected = active = False
                if raw.startswith(b'  Class descriptor'):
                    selected = b'/server/servicewatcher/ServiceWatcherImpl' in raw
                if not selected:
                    continue
                line = raw.decode().strip()
                if line.startswith('registers '):
                    count = int(line.split()[-1])
                elif line.startswith('ins '):
                    inputs = int(line.split()[-1])
                elif '|[' in line:
                    key, signature = line.split('] ', 1)[1].split(':', 1)
                    key = '.'.join(key.split('.')[-2:])
                    active = (key.split('.')[0] in (WATCH, CONN, TIMER, SWAP) and
                              key != WATCH + '.<init>' and (key != CHANGED or signature == '(Z)V'))
                    if active:
                        assert key not in code, key
                        body, catches = {}, []
                        code[key] = count - inputs, inputs, body, catches
                elif active and '|' in line:
                    addr, op = line.split('|', 1)[1].split(': ', 1)
                    body[int(addr, 16)] = op.split(' //')[0]
                elif active and (m := re.fullmatch(r'0x(\w+) - 0x(\w+)', line)):
                    lo, hi = (int(s, 16) for s in m.groups())
                elif active and line.startswith('<any> -> '):
                    catches.append((lo, hi, int(line.split()[-1], 16)))
        assert proc.returncode == 0
    return code


def policies(jar):
    """独立于 dexlib2 逐项回读访问标志和 hiddenapi 位，包括 TEST-API。"""
    result = {}
    with ZipFile(BytesIO(jar)) as z, TemporaryDirectory() as tmp:
        dex = Path(tmp) / 'classes6.dex'
        dex.write_bytes(z.read(dex.name))
        with subprocess.Popen(['dexdump', dex], stdout=subprocess.PIPE) as proc:
            for raw in proc.stdout:
                if raw.startswith(b'  Class descriptor'):
                    owner = raw.split(b"'")[1]
                elif raw.startswith(b'  Access flags'):
                    result[owner] = int(raw.split()[3], 16)
                elif raw.startswith(b'      name '):
                    name = raw.split(b"'")[1]
                elif raw.startswith(b'      type '):
                    member = (owner, name, raw.split(b"'")[1])
                elif raw.startswith(b'      access '):
                    assert member not in result, member
                    result[member] = (int(raw.split()[2], 16), 0)
                elif raw.startswith(b'      hiddenapi '):
                    result[member] = (result[member][0], int(raw.split()[2], 16))
        assert proc.returncode == 0
    return result


class Replay:
    def __init__(self, code):
        self.code = code
        self.service = object()
        self.watcher = dict(mRegistered=1, mHandler=object(), mServiceSupplier=object(),
                            mPackageMonitor=object(), mServiceListener=None, mTag='test')
        self.connection = {'this$0': self.watcher, 'mBoundServiceInfo': self.service,
                           'mForcingRebind': 0, 'mBinder': None}
        self.watcher['mServiceConnection'] = self.connection
        self.delayed, self.posted, self.events = [], [], []
        self.forced, self.guard_reads, self.depth = [], [], 0
        self.failure = None

    def invoke(self, target, args):
        owner, method = target.split(';.')
        name = method.split(':')[0]
        key = owner.split('/')[-1] + '.' + name
        if key in (CONN + '.unbind', CONN + '.bind'):
            self.events.append((name, args[0]))
            return
        if key in self.code:
            if key == CHANGED and args[1]:
                self.forced.append(self.depth)
            return self.run(key, *args)
        if name in ('myLooper', 'getLooper'):
            return self.watcher['mHandler']
        if name == 'checkState':
            assert args == [1]
        elif name == 'getServiceInfo':
            if self.failure:
                raise self.failure
            return self.service
        elif name == 'equals':
            return int(args[0] == args[1])
        elif name in ('append', 'toString', 'toShortString'):
            return args[0]
        elif name in ('postDelayed', 'post'):
            assert args[0] is self.watcher['mHandler']
            if name == 'postDelayed':
                self.delayed.append((args[2], args[1]))
            else:
                self.posted.append(args[1])
            return 1
        elif name not in ('<init>', 'unregister', 'i', 'w'):
            raise AssertionError(target)

    def run(self, key, *args):
        base, inputs, body, catches = self.code[key]
        assert inputs == len(args), key
        regs = dict(enumerate(args, base))
        following = dict(zip(body, list(body)[1:]))
        pc = 0
        for _ in range(256):
            op, _, arg = body[pc].partition(' ')
            r = [int(x) for x in re.findall(r'\bv(\d+)\b', arg)]
            next_pc = following.get(pc)
            try:
                if op.startswith('invoke-'):
                    result = self.invoke(arg.split('}, ')[1], [regs[i] for i in r])
                elif op.startswith('move-result'):
                    regs[r[0]] = result
                elif op in ('move', 'move-object'):
                    regs[r[0]] = regs[r[1]]
                elif op == 'const-string':
                    regs[r[0]] = arg.split('"')[1]
                elif op.startswith('const'):
                    regs[r[0]] = int(arg.split()[-1])
                    if op.startswith('const-wide'):
                        regs[r[0] + 1] = 0
                elif op == 'new-instance':
                    regs[r[0]] = {'class': arg.split('/')[-1][:-1]}
                elif op.startswith(('iget', 'iput')):
                    field = arg.split(';.')[1].split(':')[0]
                    obj = regs[r[1]]
                    if op.startswith('iput'):
                        obj[field] = regs[r[0]]
                    else:
                        if key in (CURRENT, CALLBACK) and field != 'this$0':
                            self.guard_reads.append((field, self.depth))
                        regs[r[0]] = obj.get(field, 0)
                elif op == 'xor-int/lit8':
                    regs[r[0]] = regs[r[1]] ^ int(arg.split()[-1])
                elif op == 'or-int/2addr':
                    regs[r[0]] |= regs[r[1]]
                elif op in ('if-eq', 'if-ne', 'if-eqz', 'if-nez'):
                    a = regs[r[0]]
                    equal = (a is None or a == 0) if op.endswith('z') else a is regs[r[1]]
                    if equal == op.startswith('if-eq'):
                        next_pc = int(arg.split()[-1], 16)
                elif op.startswith('goto'):
                    next_pc = int(arg, 16)
                elif op.startswith('monitor-'):
                    assert regs[r[0]] is self.watcher
                    self.depth += 1 if op == 'monitor-enter' else -1
                    assert self.depth >= 0
                elif op == 'move-exception':
                    regs[r[0]] = pending
                elif op == 'throw':
                    raise regs[r[0]]
                elif op == 'return-void':
                    return
                elif op in ('return', 'return-object'):
                    return regs[r[0]]
                else:
                    raise AssertionError(body[pc])
            except RuntimeError as error:
                handlers = [target for lo, hi, target in catches if lo <= pc < hi]
                if not handlers:
                    raise
                next_pc, = handlers
                pending = error
            pc = next_pc
        raise AssertionError(key)

    def die(self):
        self.run(CONN + '.onBindingDied', self.connection, 'A')

    def flush(self):
        while self.posted:
            job = self.posted.pop(0)
            self.run(job['class'] + '.run', job)
        assert self.depth == 0

    def fire(self):
        delay, job = self.delayed.pop(0)
        assert delay == 500 and job['class'] == TIMER
        self.run(TIMER + '.run', job)
        self.flush()


class ServiceRebindTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = read(IMAGE, rebind.PATH)
        cls.candidate = rebind.patch(cls.original)
        cls.old, cls.new = map(methods, (cls.original, cls.candidate))

    def check_replacement(self, code, same_service=False):
        s = Replay(code)
        s.die()
        if not same_service:
            s.service = object()
        s.run(CHANGED, s.watcher, 0)
        s.flush()
        replacement = s.watcher['mServiceConnection']
        self.assertIsNot(replacement, s.connection)
        self.assertIs(replacement['mBoundServiceInfo'], s.service)
        self.assertEqual(s.events, [('unbind', s.connection), ('bind', replacement)])
        s.run(CONN + '.onServiceConnected', replacement, 'B', object())
        s.fire()
        self.assertEqual(len(s.events), 2, '旧死亡任务拆掉了已连接的新实例')
        self.assertIs(s.watcher['mServiceConnection'], replacement)
        self.assertEqual(s.forced, [])

    def test_stale_timer_keeps_replacement(self):
        self.check_replacement(self.new)

    def test_same_service_new_connection(self):
        self.check_replacement(self.new, same_service=True)

    def test_before_and_callback_only_rollback(self):
        # 仅还原反汇编得到的原 lambda，候选中的桥接方法和其他代码仍保留。
        removed = self.new | {CALLBACK: self.old[CALLBACK]}
        for code, same in product((self.old, removed), (False, True)):
            with self.assertRaisesRegex(AssertionError, '4 != 2.*旧死亡任务拆掉了已连接的新实例'):
                self.check_replacement(code, same)

    def test_unregister_and_recovery_before_timer(self):
        for code, unregister in product((self.old, self.new), (False, True)):
            s = Replay(code)
            s.die()
            if unregister:
                s.run(WATCH + '.unregister', s.watcher)
                self.assertFalse(s.watcher['mRegistered'])
            else:
                s.run(CONN + '.onServiceConnected', s.connection, 'A', object())
                self.assertFalse(s.connection['mForcingRebind'])
            s.flush()
            before = s.watcher['mServiceConnection']
            count = len(s.events)
            s.fire()
            self.assertEqual(len(s.events) - count, 2 if code is self.old else 0)
            self.assertEqual(s.watcher['mServiceConnection'] is before, code is self.new)

    def test_guard_truth_table_and_watcher_lock(self):
        for registered, current, forcing in product((0, 1), repeat=3):
            with self.subTest(registered=registered, current=current, forcing=forcing):
                s = Replay(self.new)
                s.die()
                s.watcher['mRegistered'] = registered
                s.connection['mForcingRebind'] = forcing
                if not current:
                    # 所有字段相同，仅对象身份不同。
                    s.watcher['mServiceConnection'] = s.connection.copy()
                s.fire()
                self.assertEqual(s.forced, [1] if registered and current and forcing else [])
                fields = ['mRegistered']
                if registered:
                    fields.append('mServiceConnection')
                    if current:
                        fields.append('mForcingRebind')
                self.assertEqual(s.guard_reads, [(f, 1) for f in fields])

    def test_live_death_delay_and_coalescing(self):
        for code, connected in product((self.old, self.new), (False, True)):
            s = Replay(code)
            if connected:
                s.run(CONN + '.onServiceConnected', s.connection, 'A', object())
            s.die()
            s.die()
            self.assertEqual([delay for delay, _ in s.delayed], [500])
            self.assertFalse(s.posted or s.events or s.forced)
            s.fire()
            self.assertEqual(s.forced, [int(code is self.new)])
            self.assertEqual([op for op, _ in s.events], ['unbind', 'bind'])
            self.assertIs(s.events[0][1], s.connection)
            self.assertIs(s.events[1][1], s.watcher['mServiceConnection'])
            self.assertIsNot(s.events[1][1], s.connection)

    def test_catchall_releases_monitor_and_rethrows(self):
        for code in (self.old, self.new):
            s = Replay(code)
            s.die()
            s.failure = RuntimeError('supplier')
            with self.assertRaises(RuntimeError) as caught:
                s.fire()
            self.assertIs(caught.exception, s.failure)
            self.assertEqual(s.depth, 0)
            self.assertFalse(s.events or s.posted)

    def test_unchanged_paths_and_field_owners(self):
        self.assertEqual(self.new.keys() - self.old.keys(), {CURRENT})
        self.assertEqual([m for m in self.old if self.old[m] != self.new[m]], [CALLBACK])
        for name in (CURRENT, CALLBACK):
            owner = name.split('.')[0]
            for op in self.new[name][2].values():
                if op.startswith('iget'):
                    self.assertIn('/' + owner + ';.', op)
        bind = self.new[CONN + '.bind'][2]
        self.assertIn('bindServiceAsUser:', bind[0x76])
        self.assertIn('#int 15000', bind[0xa7])

    def test_raw_access_and_hidden_api(self):
        before, after = policies(self.original), policies(self.candidate)
        self.assertEqual(len(before), 4263 + 31390 + 38506)
        self.assertEqual(sum(bool(v[1] & 0x20) for k, v in before.items() if isinstance(k, tuple)), 6333)
        watch = b'Lcom/android/server/servicewatcher/ServiceWatcherImpl;'
        conn = watch[:-1] + b'$MyServiceConnection;'
        helper = watch, b'marbleIsCurrentConnection', b'(' + watch + conn + b')Z'
        self.assertEqual(after.pop(helper), (0x1008, 2))
        self.assertEqual(before.keys(), after.keys())
        self.assertEqual([k for k in before if before[k] != after[k]], [])

    def test_jar_tree_pins_and_metadata(self):
        from r46_erofs import Node, inventory
        nodes = inventory(IMAGE)
        tree = read(IMAGE, rebind.TREE)
        updated = rebind.patch_tree(tree, self.original)
        node = Node(0o100644, 0, 0, 1533657660, {'security.selinux': b'u:object_r:system_file:s0'})
        self.assertEqual(nodes[rebind.PATH], (node, len(self.original)))
        self.assertEqual(nodes[rebind.TREE], (node, len(tree)))
        self.assertEqual(tree, rebind.metadata(self.original))
        self.assertEqual(updated, rebind.metadata(self.candidate))
        self.assertEqual(sha256(updated).hexdigest(), rebind.TREE_TARGET)
        self.assertEqual(sha256(self.candidate).hexdigest(), rebind.TARGET)
        with ZipFile(BytesIO(self.original)) as old, ZipFile(BytesIO(self.candidate)) as new:
            self.assertEqual(old.namelist(), new.namelist())
            self.assertIsNone(new.testzip())
            self.assertEqual([k for k in old.namelist() if old.read(k) != new.read(k)], ['classes6.dex'])
            for k in old.namelist():
                a, b = old.getinfo(k), new.getinfo(k)
                for attr in ('compress_type', 'flag_bits', 'extra', 'date_time', 'external_attr', 'comment'):
                    self.assertEqual(getattr(a, attr), getattr(b, attr))
        with mock.patch.dict(rebind.PINS, {rebind.PATCHER: '0' * 64}), self.assertRaises(ValueError):
            rebind.patch(self.original)
        with self.assertRaises(ValueError):
            rebind.patch(self.candidate)
        with self.assertRaises(ValueError):
            rebind.patch_tree(updated, self.original)
        with self.assertRaises(ValueError):
            rebind.patch_tree(tree, self.candidate)

    def test_bootclasspath_precompile_mismatch(self):
        from inspect_r47_art import checksums
        vdex = 'system/framework/boot-framework.vdex'
        self.assertIn(b'/system/framework/framework.jar', read(IMAGE, 'system/etc/classpaths/bootclasspath.pb'))
        for arch in ('arm', 'arm64'):
            link = 'system/framework/' + arch + '/boot-framework.vdex'
            self.assertEqual(read(IMAGE, link), ('/' + vdex).encode())
        crcs = checksums(read(IMAGE, vdex))
        with ZipFile(BytesIO(self.original)) as old, ZipFile(BytesIO(self.candidate)) as new:
            names = [name for name in old.namelist() if name.endswith('.dex')]
            self.assertEqual(tuple(old.getinfo(name).CRC for name in names), crcs)
            stale = [name for name, crc in zip(names, crcs) if new.getinfo(name).CRC != crc]
            self.assertEqual(stale, ['classes6.dex'])
