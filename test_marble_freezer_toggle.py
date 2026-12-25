"""在 r52 和候选 DEX 上执行开关与暂停的分支，系统线程、LRU 和内核调用用桩替代。"""
from hashlib import sha256
from io import BytesIO
from itertools import product
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

import marble_freezer_toggle as toggle
from r47_sim import metadata
from stage_r50_system import WORK, read, PATH as TREE

IMAGE = WORK / 'r52-daily-trial/system.img'
APPLY = 'lambda$updateUseFreezer$2'
SWEEP = 'lambda$enableFreezer$0'


def decode(path):
    code = {}
    with subprocess.Popen(['dexdump', '-d', path], stdout=subprocess.PIPE, text=True, errors='replace') as proc:
        body = None
        for line in proc.stdout:
            if '|' not in line:
                if body is not None and name in ('dumpHeap', 'lambda$dumpHeap$28', 'enableFreezer'):
                    interval = re.fullmatch(r'\s*0x(\w+) - 0x(\w+)\s*', line)
                    handler = re.fullmatch(r'\s*(\S+) -> 0x(\w+)\s*', line)
                    if interval:
                        bounds = tuple(int(part, 16) for part in interval.groups())
                    if handler:
                        code[name + '_handlers'].append((*bounds, handler[1], int(handler[2], 16)))
                continue
            op = line.partition('|')[2].strip().split(' //')[0]
            if op.startswith('['):
                body = None
                if '] com.android.server.am.NativeApplicationThreadWrapper.dumpHeap:' in op:
                    name = 'native'
                    code[name] = body = {}
                elif '] com.android.server.am.ActivityManagerService.' in op:
                    name = op.split('ActivityManagerService.')[1].split(':')[0]
                    if name in ('dumpHeap', 'lambda$dumpHeap$28'):
                        code[name] = body = {}
                        code[name + '_handlers'] = []
                elif '] com.android.server.am.CachedAppOptimizer.' in op:
                    name = op.split('CachedAppOptimizer.')[1].split(':')[0]
                    if name in (APPLY, SWEEP, 'enableFreezer', 'updateUseFreezer', '<init>'):
                        if name == 'enableFreezer':
                            code[name + '_handlers'] = []
                        if name != '<init>' or 'ProcessDependencies;' in op:
                            code[name] = body = {}
            elif body is not None and re.match('^[0-9a-f]+: ', op):
                pc, text = op.split(': ', 1)
                body[int(pc, 16)] = text
    if proc.returncode:
        raise ValueError('DEX 反汇编失败')
    return code


class Machine:
    def __init__(self, code):
        self.code = code
        init = list(code['<init>'].values())
        # Read constructor values from the live registers at each initializer.
        self.fields = {'mFreezeHandler': 0}
        regs = {}
        for op in init:
            literal = re.match(r'const/4 (v\d+), #int (\d+)', op)
            if literal:
                regs[literal[1]] = int(literal[2])
            store = re.match(r'iput(?:-boolean)? (v\d+), .*;\.(mUseFreezer|mFreezerOverride|mFreezerDisableCount):', op)
            if store:
                self.fields[store[2]] = regs[store[1]]
        self.thread = self.pending = self.frozen = self.override = False
        self.policy = True
        self.fail_sweep = False
        self.queue = []
        self.events = []
        self.factory, self.supported, self.config = False, True, True

    def request(self, setting):
        self.setting = setting
        self.run('updateUseFreezer', {4: self})

    def drain(self):
        while self.queue:
            self.run(APPLY, {2: self, 3: self.queue.pop(0)})

    def switch(self, enabled):
        self.request('enabled' if enabled else 'disabled')
        self.drain()

    def enable(self, value):
        return self.run('enableFreezer', {6: self, 7: value})

    def invoke(self, target, args):
        name = target.split(';.')[1].split(':')[0]
        if name == 'equals': return args[0] == args[1]
        if name == 'getString': return self.setting
        if name == 'get': return 'factory' if self.factory else 'normal'
        if name == 'getBoolean': return self.config
        if name == 'isFreezerSupported': return self.supported
        if name in ('updateFreezerDebounceTimeout', 'updateFreezerExemptInstPkg'):
            self.events.append(name)
        elif name == '<init>' and 'ExternalSyntheticLambda' in target:
            args[0].append(args[2])
        elif name == 'post': self.queue.append(args[1][0])
        elif name == 'isAlive': return self.thread
        elif name == 'start': self.thread = True
        elif name == 'enableFreezer': return self.enable(args[1])
        elif name == 'forEachLruProcessesLOSP':
            self.events.append(('sweep', args[2][0]))
            self.run(SWEEP, {2: self, 3: args[2][0], 4: 'process'})
        elif name == 'isPendingFreeze': return self.pending
        elif name == 'isFrozen': return self.frozen
        elif name == 'getFreezePolicy': return self.policy
        elif name == 'hasFreezerOverride': return self.override
        elif name == 'setFreezerOverride': self.override = args[1]
        elif name == 'unfreezeAppLSP':
            self.events.append(('thaw', args[2]))
            self.pending = self.frozen = self.override = False
        elif name == 'freezeAppAsyncLSP':
            self.events.append('reschedule')
            self.pending = True
        elif name not in ('d', 'e', 'getContentResolver', 'getThreadId', 'setThreadGroupAndCpuset',
                          'append', 'toString', '<init>') and not name.startswith(('trace', 'boostPriority', 'resetPriority')):
            raise AssertionError(target)

    def run(self, method, regs):
        code = self.code[method]
        next_pc = dict(zip(code, list(code)[1:]))
        pc, stack = 0, []
        for _ in range(128):
            current = pc
            text = code[pc]
            pc = next_pc.get(pc)
            op, _, arg = text.partition(' ')
            r = [int(n) for n in re.findall(r'\bv(\d+)\b', arg)]
            if op.startswith('return'):
                if stack: raise AssertionError('monitor leak')
                return regs[r[0]] if r else None
            if op == 'nop': continue
            if op == 'monitor-enter': stack.append(regs[r[0]])
            elif op == 'monitor-exit':
                if stack.pop() != regs[r[0]]: raise AssertionError('monitor order')
            elif op.startswith('const-string'): regs[r[0]] = arg.split('"')[1]
            elif op.startswith('const/'): regs[r[0]] = int(arg.split('#int ')[1])
            elif op.startswith('move-result'): regs[r[0]] = result
            elif op == 'move-object': regs[r[0]] = regs[r[1]]
            elif op == 'new-instance': regs[r[0]] = [arg.split(', ')[1]] if 'ExternalSyntheticLambda' not in arg else []
            elif op.startswith(('iget', 'iput')):
                field = arg.split(';.')[1].split(':')[0]
                if op.startswith('iget'):
                    regs[r[0]] = self.fields.get(field, field)
                else:
                    self.fields[field] = regs[r[0]]
                    if field == 'mUseFreezer' and regs[r[0]] and not self.fields['mFreezeHandler']:
                        self.events.append('early')
            elif op == 'move-exception': regs[r[0]] = 'sweep error'
            elif op == 'throw' or (self.fail_sweep and 'forEachLruProcessesLOSP:' in arg):
                pc = next((target for start, end, kind, target in self.code[method + '_handlers']
                           if start <= current < end and kind == '<any>'), None)
                if pc is None:
                    if stack: raise AssertionError('monitor leak on error')
                    raise RuntimeError(regs[r[0]])
            elif op.startswith('invoke-'):
                result = self.invoke(arg.split('}, ')[1], [regs[n] for n in r])
            elif op == 'goto': pc = int(arg, 16)
            elif op.startswith('if-'):
                a = regs[r[0]]
                b = 0 if op.endswith('z') else regs[r[1]]
                cond = op[3:].rstrip('z')
                if {'eq': lambda: a == b, 'ne': lambda: a != b, 'le': lambda: a <= b,
                    'ge': lambda: a >= b}[cond]():
                    pc = int(arg.rsplit(' ', 1)[1], 16)
            elif op == 'add-int/2addr': regs[r[0]] += regs[r[1]]
            elif op == 'sub-int/2addr': regs[r[0]] -= regs[r[1]]
            elif op == 'xor-int/lit8': regs[r[0]] = regs[r[1]] ^ int(arg.split('#int ')[1])
            else: raise AssertionError(text)
        raise AssertionError('loop')


class ToggleTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = read(IMAGE, toggle.PATH)
        cls.after = toggle.patch(cls.before)
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'classes.dex'
            for name, jar in [('old', cls.before), ('new', cls.after)]:
                with ZipFile(BytesIO(jar)) as z:
                    path.write_bytes(z.read('classes.dex'))
                setattr(cls, name, decode(path))

    def test_jar_and_tree(self):
        with ZipFile(BytesIO(self.before)) as a, ZipFile(BytesIO(self.after)) as b:
            self.assertEqual(a.namelist(), b.namelist())
            self.assertEqual([p for p in a.namelist() if a.read(p) != b.read(p)], ['classes.dex'])
        self.assertEqual(metadata(self.before), read(IMAGE, TREE))
        self.assertEqual(sha256(metadata(self.after)).hexdigest(), toggle.TREE_TARGET)
        for data in (self.before[:-1], self.after):
            with self.assertRaises(ValueError): toggle.patch(data)

    def test_pause_outside_lock_after_checks(self):
        for code in (self.old, self.new):
            instructions = code['dumpHeap']
            def find(token):
                return next(pc for pc, op in instructions.items() if token in op)
            self.assertLess(find('checkCallingPermission:'), find('monitor-enter'))
            self.assertLess(find('monitor-enter'), find('enforceDebuggable:'))
            self.assertLess(find('enforceDebuggable:'), find('monitor-exit'))
            self.assertLess(find('enforceDebuggable:'), find('enableFreezer:'))
            self.assertLess(find('enableFreezer:'), find('.dumpHeap:'))
            self.assertEqual(find('traceAfterProcUnlock:') < find('enableFreezer:'), code is self.new)
            self.assertEqual(instructions[find('.dumpHeap:')], self.old['dumpHeap'][0x45])
            self.assertIn('android.permission.SET_ACTIVITY_WATCHER', instructions[2])

    def test_first_pause_sweep_failure(self):
        for code in (self.old, self.new):
            m = Machine(code)
            m.switch(True)
            m.fail_sweep = True
            with self.assertRaisesRegex(RuntimeError, 'sweep error'):
                m.enable(False)
            self.assertEqual(m.fields['mFreezerDisableCount'], int(code is self.old))
            self.assertEqual(m.fields['mFreezerOverride'], code is self.old)
            if code is self.new:
                m.fail_sweep = False
                self.assertTrue(m.enable(False))
                self.assertTrue(m.enable(True))
                self.assertEqual(m.fields['mFreezerDisableCount'], 0)

    def test_native_no_callback(self):
        self.assertEqual(self.old['native'], {0: 'return-void'})
        body = self.new['dumpHeap']
        self.assertIn('enforceDebuggable:', body[0x26])
        self.assertEqual(body[0x29], 'instance-of v12, v2, Lcom/android/server/am/NativeApplicationThreadWrapper;')
        self.assertTrue(body[0x2b].startswith('if-nez v12,'))
        self.assertEqual(body[0x2b].split()[-1], body[0x24].split()[-1])
        self.assertIn('IllegalArgumentException;', body[int(body[0x2b].split()[-1], 16)])

    def test_pause_exception_paths(self):
        # Follow actual DEX handler targets and resume arguments. No heap data is requested.
        def handler(name, pc, error='<any>'):
            return next(target for start, end, kind, target in self.new[name + '_handlers']
                        if start <= pc < end and kind in (error, '<any>'))
        name = 'dumpHeap'
        body = self.new[name]
        call = next(pc for pc, op in body.items() if '.dumpHeap:' in op)
        pause = next(pc for pc, op in body.items() if '.enableFreezer:' in op)
        self.assertEqual(body[pause - 3], 'move-object/from16 v10, v18')
        self.assertEqual(body[pause - 1], 'const/4 v12, #int 0')
        failure = handler(name, call)
        self.assertEqual(body[failure], 'move-exception v11')
        self.assertEqual(body[failure + 1], 'const/4 v12, #int 1')
        self.assertEqual(body[failure + 2], body[pause])
        self.assertEqual(body[failure + 5], 'throw v11')
        remote = handler(name, failure + 5, 'Landroid/os/RemoteException;')
        self.assertIn('IllegalStateException;', body[remote])
        cleanup = handler(name, failure + 5)
        self.assertEqual(handler(name, pause), cleanup)
        self.assertEqual(body[cleanup], 'move-exception v11')
        close = int(body[cleanup + 1].split()[-1], 16)
        self.assertIn('if-eqz v10', body[close])
        self.assertIn('ParcelFileDescriptor;.close:', body[close + 2])
        callback = 'lambda$dumpHeap$28'
        original = self.old[callback]
        changed = self.new[callback]
        self.assertEqual({k: changed[k] for k in original}, original)
        failed = handler(callback, 0)
        self.assertEqual(changed[failed], 'move-exception v2')
        self.assertEqual([changed[failed+i] for i in (1, 3, 4)], [original[i] for i in (3, 5, 6)])
        self.assertEqual(changed[failed+7], 'throw v2')

    def test_disable_and_resume(self):
        for code in (self.old, self.new):
            for state, policy in product(('pending', 'frozen'), (True, False)):
                m = Machine(code)
                m.switch(True)
                self.assertEqual('early' in m.events, code is self.old)
                setattr(m, state, True)
                m.switch(False)
                self.assertEqual(getattr(m, state), code is self.old)
                self.assertEqual(('thaw', 19) in m.events, code is self.new)
                m.policy = policy
                m.switch(True)
                self.assertEqual('reschedule' in m.events, code is self.new and policy)
                self.assertFalse(m.override)

    def test_duplicate_setting_during_dump(self):
        for code in (self.old, self.new):
            m = Machine(code)
            m.switch(True)
            m.enable(False)
            m.switch(True)
            self.assertEqual(m.fields['mFreezerDisableCount'], int(code is self.new))
            self.assertEqual(m.fields['mFreezerOverride'], code is self.new)
            self.assertEqual(m.events.count('updateFreezerDebounceTimeout'), 2)
            self.assertEqual(m.events.count('updateFreezerExemptInstPkg'), 2)

    def test_nested_dumps_and_settings(self):
        for sequence in product('+-01', repeat=5):
            m = Machine(self.new)
            enabled, pauses = False, 0
            for command in sequence:
                if command in '01':
                    enabled = command == '1'
                    m.switch(enabled)
                elif command == '+':
                    pauses += 1
                    self.assertTrue(m.enable(False))
                elif pauses:
                    pauses -= 1
                    self.assertTrue(m.enable(True))
                else:
                    self.assertFalse(m.enable(True))
                self.assertEqual(m.fields['mUseFreezer'], enabled, sequence)
                self.assertEqual(m.fields['mFreezerDisableCount'], pauses + int(not enabled), sequence)
                self.assertEqual(m.fields['mFreezerOverride'], not enabled or pauses > 0, sequence)

    def test_factory_device_config_and_support(self):
        for setting, factory, config, support in product(('enabled', 'disabled', None), (0, 1), (0, 1), (0, 1)):
            m = Machine(self.new)
            m.factory, m.config, m.supported = factory, config, support
            m.request(setting)
            self.assertFalse(m.fields['mUseFreezer'])
            m.drain()
            expected = not factory and support and (setting == 'enabled' or (setting is None and config))
            self.assertEqual(m.fields['mUseFreezer'], expected)
            self.assertEqual(m.thread, expected)

    def test_queued_changes(self):
        m = Machine(self.new)
        for setting in ('enabled', 'disabled', 'disabled', 'enabled'):
            m.request(setting)
        self.assertFalse(m.fields['mUseFreezer'])
        m.enable(False)
        m.drain()
        self.assertTrue(m.fields['mUseFreezer'])
        self.assertTrue(m.fields['mFreezerOverride'])
        self.assertTrue(m.enable(True))
        self.assertEqual([e for e in m.events if isinstance(e, tuple)], [('sweep', True)])
