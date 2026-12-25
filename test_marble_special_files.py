"""从 r53 真实 DEX 读取指令，模拟特殊文件批次与两个槽位的异步回调。"""
from hashlib import sha256
from io import BytesIO
from itertools import permutations, product
from pathlib import Path
from struct import unpack_from
import re
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from xml.etree import ElementTree
from zipfile import ZipFile

import marble_special_files as special
from stage_r50_system import WORK, read

IMAGE = WORK / 'r53-stability-trial/system.img'
REQUEST = 'requestSpecialFile'
CALLBACK = 'addSpecialFileResult'


def methods(jar):
    with ZipFile(BytesIO(jar)) as z, TemporaryDirectory() as tmp:
        dex = z.read('classes.dex')
        path = Path(tmp) / 'classes.dex'
        path.write_bytes(dex)
        subprocess.run(['dexdump', '-c', path], check=True, capture_output=True)
        result = {}
        with subprocess.Popen(['dexdump', '-d', path], stdout=subprocess.PIPE, text=True, errors='replace') as p:
            body = None
            for line in p.stdout:
                op = line.partition('|')[2].strip().split(' //')[0]
                if op.startswith('['):
                    name = re.search(
                        r'\.(?:HwCarrierConfigCardManager\.(requestSpecialFile|addSpecialFileResult|destory|reportIccRecordInstance|marble\w+)'
                        r'|HwCarrierConfigCardRecord\.(getRecordFlag|resetRecords|isCDMAValid|marble\w+)'
                        r'|HwSIMRecords\$2\.(handleMessage)|HwSIMRecords\$GlobalChecker\.(updateCarrierFileIfNeed)'
                        r'|HwSIMRecords\.(updateCarrierFile|loadSpecialPathFile|marble\w+)'
                        r'|HwRuimRecords\.(updateCarrierFile|getCdmaGsmImsiFail)|HwIccRecordsEx\.(marbleProfile)):', op)
                    body = None
                    if name:
                        key = next(n for n in name.groups() if n)
                        if name[6]: key = 'ruim_' + key
                        body = result[key] = {}
                        start = int(op[1:op.index(']')], 16) + 16
                elif op and body is not None:
                    pc, text = op.split(': ', 1)
                    if text.startswith('packed-switch '):
                        address = start + 2 * int(text.split()[-1], 16)
                        kind, count, first = unpack_from('<HHi', dex, address)
                        if kind != 0x100: raise AssertionError('事件跳转表损坏')
                        offsets = unpack_from(f'<{count}i', dex, address + 8)
                        result['events'] = {first+i: int(pc, 16)+off for i, off in enumerate(offsets)}
                    body[int(pc, 16)] = text
        if p.returncode:
            raise AssertionError('反汇编失败')
        return dex, result


class Batch:
    def __init__(self, code):
        self.code = code
        self.count = [0, 0]
        self.state = [0, 0]
        self.fields = dict(mSpecialFileCount=self.count, mSpecialFileRequestState=self.state,
                           mSimRecords=[1, 2], mCardRecords=[1, 2], HW_DBG=False)
        self.attempts = []
        self.results = []
        self.completed = []

    def start(self, slot, files, answers):
        self.answers = iter(answers)
        waiting = self.execute(REQUEST, {7: self, 8: slot, 9: files})
        # 对应 checkSimMatchInfo 中 requestSpecialFile 的两个返回分支。
        self.state[slot] = 1 if waiting else 2
        return waiting

    def callback(self, slot, item, ok=True):
        self.execute(CALLBACK, {3: self, 4: ok, 5: item[0], 6: item[1], 7: 'synthetic' if ok else None, 8: slot})

    def invoke(self, name, args):
        if name == 'checkParaAndData': return args[1] in (0, 1)
        if name == 'iterator': return list(args[0])
        if name == 'hasNext': return bool(args[0])
        if name == 'next': return args[0].pop(0)
        if name == 'getFilePath': return args[0][0]
        if name == 'getFileId': return args[0][1]
        if name == 'loadCarrierFile':
            self.attempts.append(tuple(args))
            return next(self.answers)
        if name == 'setSpecialFileValue': self.results.append(tuple(args))
        elif name == 'reportSpecialFileComplete':
            self.completed.append(args[1])
            self.state[args[1]] = 2
        elif name in ('append', 'toString'): return args[0]
        elif name not in ('setSpecialFiles', 'logd', 'loge', '<init>'): raise AssertionError(name)

    def field(self, obj, name):
        return self.fields[name]

    def execute(self, name, regs, pc=0, stop=None):
        body = self.code[name]
        following = dict(zip(body, list(body)[1:]))
        for _ in range(512):
            if pc == stop: return
            text = body[pc]
            pc = following.get(pc)
            op, _, arg = text.partition(' ')
            r = [int(x) for x in re.findall(r'\bv(\d+)\b', arg)]
            if op.startswith('invoke-'):
                value = self.invoke(arg.split(';.')[1].split(':')[0], [regs[i] for i in r])
            elif op.startswith('move-result'): regs[r[0]] = value
            elif op.startswith('sget-'): regs[r[0]] = self.fields[arg.split(';.')[1].split(':')[0]]
            elif op.startswith('aget'): regs[r[0]] = regs[r[1]][regs[r[2]]]
            elif op in ('aput', 'aput-boolean', 'aput-object'): regs[r[1]][regs[r[2]]] = regs[r[0]]
            elif op == 'add-int/2addr': regs[r[0]] += regs[r[1]]
            elif op == 'add-int/lit8': regs[r[0]] = regs[r[1]] + int(arg.split()[-1])
            elif op == 'new-instance':
                if 'ConcurrentHashMap;' in arg: regs[r[0]] = {}
                else: regs[r[0]] = [] if 'ArrayList;' in arg else 'stub'
            elif op == 'const-string': regs[r[0]] = arg.split('"')[1]
            elif op == 'const/4': regs[r[0]] = int(arg.split()[-1])
            elif op == 'instance-of': regs[r[0]] = isinstance(regs[r[1]], self.types[arg.split('/')[-1][:-1]])
            elif op in ('iput-object', 'iput', 'iput-boolean'):
                regs[r[1]][arg.split(';.')[1].split(':')[0]] = regs[r[0]]
            elif op == 'and-int/lit8': regs[r[0]] = regs[r[1]] & int(arg.split()[-1])
            elif op == 'or-int/lit8': regs[r[0]] = regs[r[1]] | int(arg.split()[-1])
            elif op in ('iget-object', 'iget', 'iget-boolean'): regs[r[0]] = self.field(regs[r[1]], arg.split(';.')[1].split(':')[0])
            elif op in ('move-object', 'move-object/from16'): regs[r[0]] = regs[r[1]]
            elif op == 'array-length': regs[r[0]] = len(regs[r[1]])
            elif op == 'packed-switch': pc = self.code['events'].get(regs[r[0]], pc)
            elif op == 'if-ltz':
                if regs[r[0]] < 0: pc = int(arg.split()[-1], 16)
            elif op == 'if-ge':
                if regs[r[0]] >= regs[r[1]]: pc = int(arg.split()[-1], 16)
            elif op in ('check-cast', 'nop'): pass
            elif op in ('goto', 'goto/16'): pc = int(arg, 16)
            elif op in ('if-eq', 'if-ne', 'if-eqz', 'if-nez'):
                a = regs[r[0]]
                equal = (a is None or a == 0) if op.endswith('z') else a == regs[r[1]]
                if equal == op.startswith('if-eq'): pc = int(arg.split()[-1], 16)
            elif op in ('return', 'return-object'): return regs[r[0]]
            elif op == 'return-void': return
            else: raise AssertionError(text)
        raise AssertionError('循环没有结束')


class SpecialTests(TestCase):
    @classmethod
    def setUpClass(cls):
        rules = ElementTree.fromstring(read(IMAGE, 'cust/global/carrier/rule/xml/simInfo_mapping.xml'))
        cls.files = [(d.findtext("string[@key='match_path']"), d.findtext("string[@key='match_file']"))
                     for d in rules.findall("./dict/array[@key='carrier']/dict")
                     if int(d.findtext("string[@key='rule_id']", '0'), 0) & 64]
        cls.jar = read(IMAGE, special.PATH)
        cls.candidate = special.patch(cls.jar)
        cls.source, cls.old = methods(cls.jar)
        cls.output, cls.new = methods(cls.candidate)

    def test_partial_failure_old_and_new(self):
        self.assertEqual(len(self.files), 4)
        self.assertEqual(len(set(self.files)), 2)
        for code in (self.old, self.new):
            b = Batch(code)
            b.start(0, self.files, [True, False, True, True])
            self.assertEqual(b.count[0], 0 if code is self.old else 3)
            self.assertEqual(len(b.attempts), 2 if code is self.old else 4)
            b.callback(0, self.files[0])
            self.assertEqual(len(b.results), 0 if code is self.old else 1)

    def test_each_submission_and_delivery_order(self):
        for slot, mask in product((0, 1), product((False, True), repeat=4)):
            selected = [i for i, ok in enumerate(mask) if ok]
            for order in permutations(selected):
                b = Batch(self.new)
                self.assertEqual(bool(b.start(slot, self.files, mask)), bool(selected))
                self.assertEqual(b.attempts, [(slot + 1, *item) for item in self.files])
                for n, i in enumerate(order):
                    self.assertEqual(b.count[slot], len(order) - n)
                    self.assertFalse(b.completed)
                    b.callback(slot, self.files[i], ok=i % 2 == 0)
                self.assertEqual(b.count, [0, 0])
                self.assertEqual(b.completed, [slot] if selected else [])
                self.assertEqual(len(b.results), len(selected))
                b.callback(slot, self.files[0])
                self.assertEqual(len(b.results), len(selected))
                self.assertEqual(b.count, [0, 0])

    def test_reset_and_other_slot(self):
        for code in (self.old, self.new):
            b = Batch(code)
            for slot in (0, 1): b.start(slot, self.files, [True] * 4)
            # 原厂销毁槽位 0 后，模拟仅在旧回调通过上游销毁检查时的行为。
            b.state[0] = b.count[0] = 0
            b.callback(0, self.files[0])
            self.assertEqual(b.count, [-1 if code is self.old else 0, 4])
            for f in self.files: b.callback(1, f)
            self.assertEqual(b.completed, [1])
            self.assertEqual(b.count[1], 0)

    def test_scope_and_tree(self):
        tree = read(IMAGE, special.TREE)
        self.assertEqual(special.patch_tree(tree, self.jar), special.metadata(self.candidate))
        self.assertEqual(sha256(self.output).hexdigest(), special.DEX_TARGET)
        self.assertEqual(len(self.output), len(self.source))
        allowed = set(range(8, 32))
        for offset, old, new in special.EDITS:
            allowed.update(range(offset, offset + len(bytes.fromhex(new))))
        self.assertFalse({i for i, (a, b) in enumerate(zip(self.output, self.source)) if a != b} - allowed)
        for bad in (self.jar[:-1], self.candidate):
            with self.assertRaises(ValueError): special.patch(bad)
        with self.assertRaises(ValueError): special.patch_tree(tree, self.candidate)
