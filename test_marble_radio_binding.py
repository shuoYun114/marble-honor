"""基于 r54 DEX 执行 HIDL 回调绑定片段。服务、死亡通知和异常均由内存桩产生。"""
from hashlib import sha256
from io import BytesIO
from itertools import product
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from xml.etree import ElementTree
from zipfile import ZipFile

import marble_radio_binding as radio
from stage_r50_system import WORK, read

IMAGE = WORK / 'r54-display-trial/system.img'
STARTS = {'getRadioProxy': (0xe0, 0x140, 7), 'getRadioServiceProxy': (0x52e, 0x5fa, 11)}


def extract(jar):
    with ZipFile(BytesIO(jar)) as z, TemporaryDirectory() as tmp:
        dex = z.read('classes.dex')
        path = Path(tmp) / 'base.dex'
        path.write_bytes(dex)
        subprocess.run(['dexdump', '-c', path], check=True, capture_output=True)
        result, positions, exceptions = {}, {}, {}
        with subprocess.Popen(['dexdump', '-d', path], stdout=subprocess.PIPE) as p:
            name = None
            for raw in p.stdout:
                if b'|[' in raw:
                    match = re.search(rb'\.RIL\.(getRadioProxy:\(\)|getRadioServiceProxy:\(I\))', raw)
                    name = match[1].split(b':')[0].decode() if match else None
                    if name:
                        result[name], positions[name], exceptions[name] = {}, {}, []
                elif name:
                    line = raw.decode(errors='replace').strip()
                    if '|' in line:
                        pc, op = line.split('|', 1)[1].split(': ', 1)
                        result[name][int(pc, 16)] = op.split(' //')[0]
                    elif match := re.fullmatch(r'0x(\w+) line=(\d+)', line):
                        positions[name][int(match[1], 16)] = int(match[2])
                    elif match := re.fullmatch(r'0x(\w+) - 0x(\w+)', line):
                        begin, end = int(match[1], 16), int(match[2], 16)
                    elif match := re.fullmatch(r'Landroid/os/RemoteException; -> 0x(\w+)', line):
                        exceptions[name].append((begin, end, int(match[1], 16)))
        if p.returncode: raise AssertionError('DEX 反汇编失败')
        return dex, result, positions, exceptions


class Slot:
    def __init__(self, slot, extracted):
        _, self.code, _, self.handlers = extracted
        self.slot = slot
        self.radio, self.response, self.indication, self.recipient = (object() for _ in range(4))
        self.proxy = {'mRadioProxy': None}
        self.fields = dict(mRadioProxy=None, mRadioResponse=self.response,
                           mRadioIndication=self.indication, mRadioProxyDeathRecipient=self.recipient,
                           mServiceCookies=object(), mIsRadioProxyInitialized=0)
        self.callbacks, self.deaths, self.failures = [], [], []
        self.registered = []
        self.cookie = 1 << 35

    def bind(self, name, failure=None, death=False):
        # 已获得非空 HIDL 服务，持有原有 RIL 锁。getRadioServiceProxy 的 00db 设置 v3=1。
        code = self.code[name]
        pc, _, owner = STARTS[name]
        cache = self.fields if name == 'getRadioProxy' else self.proxy
        if cache['mRadioProxy'] is None:
            cache['mRadioProxy'] = self.radio
        if name == 'getRadioProxy':
            cleanup, = [i for i, op in code.items() if op.startswith('iput-object v5, v7') and 'mRadioProxy:' in op]
            end = min(i for i, op in code.items() if i > cleanup and 'mRadioProxy:' in op)
        else:
            cleanup, = [i for i, op in code.items() if 'RadioServiceProxy;.clear:()V' in op]
            end = min(i for i, op in code.items() if i > cleanup and 'RadioServiceProxy;.isEmpty:()Z' in op)
        regs = {owner: self, 0: 0, 3: 1, 4: self.proxy}
        if name == 'getRadioProxy': regs[5] = None
        next_pc = dict(zip(code, list(code)[1:]))
        caught = cleared = False
        error = object()
        for _ in range(48):
            if pc == end:
                if not cleared: return 'returned'
                assert cache['mRadioProxy'] is None
                return 'remote exception' if caught else 'rejected'
            text = code[pc]
            cmd, _, arg = text.partition(' ')
            r = [int(v) for v in re.findall(r'\bv(\d+)\b', arg)]
            if cmd == 'iput-object':
                assert pc == cleanup and regs[r[1]] is self and 'mRadioProxy:' in arg
                self.fields['mRadioProxy'] = regs[r[0]]
                cleared = True
            elif cmd == 'new-instance' and 'StringBuilder;' in arg:
                regs[r[0]] = 'log'
            elif cmd == 'move-exception':
                assert caught
                regs[r[0]] = error
            elif cmd in ('iget-object', 'iget-boolean'):
                assert regs[r[1]] is self
                regs[r[0]] = self.fields[arg.split(';.')[1].split(':')[0]]
            elif cmd == 'iput-boolean':
                assert regs[r[1]] is self and 'mIsRadioProxyInitialized:Z' in arg
                if failure != 'false': assert regs[r[0]] == (0 if caught else 1)
                self.fields['mIsRadioProxyInitialized'] = regs[r[0]]
            elif cmd.startswith('invoke-'):
                method = arg.split(';.')[1].split(':')[0]
                args = [regs[key] for key in r]
                if method == 'clear':
                    assert pc == cleanup and args[0] is self.proxy
                    assert (regs[12] is error if caught else regs[12] == 'linkToDeath')
                    self.proxy['mRadioProxy'] = None
                    cleared = True
                elif method in ('<init>', 'append', 'toString', 'riljLoge'):
                    val = 'log'
                elif method == 'getHidl':
                    assert args[0] is self.proxy
                    val = args[0]['mRadioProxy']
                elif method == 'get':
                    assert args == [self.fields['mServiceCookies'], 0]
                    val = self
                elif method == 'incrementAndGet':
                    assert args == [self]
                    self.cookie += 1
                    val = self.cookie
                elif method in ('linkToDeath', 'setResponseFunctions'):
                    if method == 'linkToDeath':
                        assert r[3] == r[2] + 1
                        assert args == [self.radio, self.recipient, self.cookie, 'wide-high']
                    else:
                        assert args == [self.radio, self.response, self.indication]
                    if method == failure:
                        catches = [target for a, b, target in self.handlers[name] if a <= pc < b]
                        assert len(catches) == 1
                        caught = True
                        pc = catches[0]
                        self.failures.append(failure)
                        continue
                    if death and method == 'setResponseFunctions':
                        # 模拟同 cookie 的 RilHandler 在取得 reset 锁之前清标记。
                        self.fields['mIsRadioProxyInitialized'] = 0
                    if method == 'linkToDeath':
                        val = int(failure != 'false')
                        if val: self.deaths.append(self.cookie)
                    else:
                        self.callbacks.append((self.slot, self.cookie))
                        self.registered.append(args[0])
                else: raise AssertionError(text)
            elif cmd in ('move-result-object', 'move-result'): regs[r[0]] = val
            elif cmd == 'const-string': regs[r[0]] = arg.split('"')[1]
            elif cmd == 'move-result-wide': regs[r[0]], regs[r[0]+1] = val, 'wide-high'
            elif cmd == 'const/4': regs[r[0]] = int(arg.split()[-1])
            elif cmd == 'check-cast': assert regs[r[0]] is self
            elif cmd.startswith('goto') or (cmd == 'if-nez' and regs[r[0]]):
                pc = int(arg.split()[-1], 16)
                continue
            elif cmd != 'if-nez': raise AssertionError(text)
            pc = next_pc[pc]
        raise AssertionError('绑定分支未结束')


class RadioTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jar = read(IMAGE, radio.PATH)
        cls.candidate = radio.patch(cls.jar)
        cls.old = extract(cls.jar)
        cls.new = extract(cls.candidate)

    def test_rebind_on_same_or_other_entry(self):
        for slot, entry, retry, failure in product((0, 1), STARTS, STARTS, ('linkToDeath', 'setResponseFunctions')):
            for source in (self.old, self.new):
                with self.subTest(slot=slot, entry=entry, retry=retry, failure=failure, changed=source is self.new):
                    current, peer = Slot(slot, source), Slot(1-slot, source)
                    self.assertEqual(current.bind(entry, failure), 'remote exception')
                    self.assertEqual(current.fields['mIsRadioProxyInitialized'], int(source is self.old))
                    self.assertFalse(current.callbacks)
                    self.assertEqual(peer.bind(retry), 'returned')
                    self.assertEqual(current.bind(retry), 'returned')
                    self.assertEqual(current.callbacks, [(slot, (1 << 35)+2)] if source is self.new else [])
                    self.assertEqual(peer.callbacks, [(1-slot, (1 << 35)+1)])
                    self.assertEqual(current.fields['mIsRadioProxyInitialized'], 1)

    def test_success_and_repeated_failure(self):
        for code in (self.old, self.new):
            for first in STARTS:
                s = Slot(0, code)
                s.bind(first)
                for repeat in STARTS: s.bind(repeat)
                self.assertEqual(len(s.deaths), 1)
                self.assertEqual(len(s.callbacks), 1)
        s = Slot(1, self.new)
        for i in range(8):
            s.bind(list(STARTS)[i % 2], 'setResponseFunctions')
            self.assertFalse(s.fields['mIsRadioProxyInitialized'])
        s.bind('getRadioServiceProxy')
        self.assertEqual(s.callbacks, [(1, (1 << 35)+9)])
        self.assertEqual(len(set(s.deaths)), 9)

    def test_death_while_registering(self):
        for first, retry, source in product(STARTS, STARTS, (self.old, self.new)):
            s = Slot(0, source)
            s.bind(first, death=True)
            self.assertEqual(s.fields['mIsRadioProxyInitialized'], 0)
            s.bind(retry)
            self.assertEqual(s.callbacks, [(0, (1 << 35)+1), (0, (1 << 35)+2)])

    def test_only_hidl_registration_handlers_change(self):
        self.assertEqual(set(self.new[1]), set(STARTS))
        self.assertEqual(self.old[2], self.new[2])
        for name, (link, bind, rollback) in {'getRadioProxy': (0xf7, 0x100, 0x14f),
                                           'getRadioServiceProxy': (0x547, 0x552, 0x62e)}.items():
            source, target = self.old[1][name], self.new[1][name]
            self.assertEqual(source, {pc: op for pc,op in target.items() if pc < rollback})
            self.assertTrue(set(self.new[2][name]).issubset(target))
            self.assertIn(';.linkToDeath:', target[link])
            self.assertIn(';.setResponseFunctions:', target[bind])
            for pc in range(rollback):
                before, after = ([h for a,b,h in data[3][name] if a <= pc < b] for data in (self.old,self.new))
                if link <= pc < link+3 or bind <= pc < bind+3:
                    self.assertEqual(after, [rollback])
                    self.assertEqual(before, [0x139 if name == 'getRadioProxy' else 0xd8])
                else:
                    self.assertEqual(after, before)

    def test_without_handler_reproduces(self):
        reverted = (*self.new[:3], self.old[3])
        for entry in STARTS:
            s = Slot(0, reverted)
            s.bind(entry, 'setResponseFunctions')
            s.bind(entry)
            self.assertFalse(s.callbacks)

    def test_release_and_tree(self):
        tree = read(IMAGE, radio.TREE)
        self.assertEqual(radio.patch_tree(tree,self.jar), radio.metadata(self.candidate))
        self.assertEqual(sha256(self.new[0]).hexdigest(), radio.DEX_TARGET)
        for bad in (self.candidate, self.jar[:-1]):
            with self.assertRaises(ValueError): radio.patch(bad)
            with self.assertRaises(ValueError): radio.patch_tree(tree, bad)
        with self.assertRaises(ValueError): radio.patch_tree(tree[:-1], self.jar)

    def test_marble_radio_instances(self):
        for variant in ('marble', 'marblein'):
            xml = read(WORK/'r43/odm.img', f'etc/vintf/manifest_{variant}.xml')
            doc = ElementTree.fromstring(xml)
            names = {node.text for node in doc.findall("./hal[@format='hidl'][name='android.hardware.radio']/fqname")}
            self.assertTrue({'@1.6::IRadio/slot1', '@1.6::IRadio/slot2'}.issubset(names))
