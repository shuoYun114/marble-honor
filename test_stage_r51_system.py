"""从真实 r50 JAR 和候选的反汇编指令分别执行卡型判定。"""
import json
from io import BytesIO
import os
from itertools import product
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import build_dsu
import preflight_r51
import stage_r51_system as stage
from verify_dsu_r18 import verify_paths


def disassemble(jar):
    methods = {}
    with ZipFile(BytesIO(jar)) as archive, TemporaryDirectory() as tmp:
        data = archive.read('classes.dex')
        path = Path(tmp) / 'classes.dex'
        path.write_bytes(data)
        subprocess.run(['dexdump', '-c', path], check=True, capture_output=True)
        with subprocess.Popen(['dexdump', '-d', path], stdout=subprocess.PIPE,
                              text=True, errors='replace') as process:
            current = None
            for line in process.stdout:
                text = line.partition('|')[2].strip()
                if text.startswith('['):
                    name = re.search(r'\.HwCarrierConfigCardRecord\.(isCDMAValid|getRecordFlag|getImsi|getMccmnc):', text)
                    current = None
                    if name:
                        current = methods[name[1]] = {}
                elif text and current is not None:
                    addr, instruction = text.split(': ', 1)
                    current[int(addr, 16)] = instruction.split(' //')[0].replace(',', '').split()
        if process.returncode:
            raise ValueError('DEX 反汇编不完整')
    return data, methods


def execute(methods, name, fields, hint):
    # 只模拟有关方法的指令，调用卡型接口时返回给定的提示。未识别指令直接报错。
    ops = methods[name]
    regs = {}
    pc = 0
    for _ in range(80):
        op, *args = ops[pc]
        jump = False
        if op.startswith('iget'):
            regs[args[0]] = fields[args[-1].split(';.')[1].split(':')[0]]
        elif op.startswith('const/'):
            regs[args[0]] = int(args[-1])
        elif op == 'const-string':
            regs[args[0]] = args[-1].strip('"')
        elif op == 'sget-object' and 'GCF_CARD_CDMA_PLMNS' in args[-1]:
            regs[args[0]] = None
        elif op.startswith('invoke-'):
            target = args[-1].split(';.')[1].split(':')[0]
            if target == 'isCDMAValid':
                value = execute(methods, target, fields, hint)
            elif target == 'isCDMASimCard':
                value = hint
            elif target == 'getDefault':
                value = object()
            elif target == 'equals':
                value = regs['v0'] == regs['v3']
            elif target == 'isEmpty':
                value = not regs['v0']
            else:
                raise AssertionError(target)
        elif op.startswith('move-result'):
            regs[args[0]] = value
        elif op == 'or-int/lit8':
            regs[args[0]] = regs[args[1]] | int(args[-1])
        elif op in ('if-nez', 'if-eqz'):
            x = regs[args[0]]
            jump = (x is None or x == 0) == (op == 'if-eqz')
        elif op == 'if-ne':
            jump = regs[args[0]] != regs[args[1]]
        elif op == 'goto':
            jump = True
        elif op.startswith('return'):
            return regs[args[0]]
        else:
            raise AssertionError(ops[pc])
        pc = int(args[-1], 16) if jump else min(addr for addr in ops if addr > pc)
    raise AssertionError('卡型判定未结束')


READY = dict(mSlotId=0, mIsSingleModeCdmaCard=False, mHasGsmMode=True, mHasCDMAMode=False,
             mIsCDMAValid=False, mCImsi=None, mCMccmnc=None, mGImsi='test', mGMccmnc='00102',
             mIccid='test-card', mRecordFlag=0x7a)


class ReleaseTests(unittest.TestCase):
    def test_mounted_report_required(self):
        previous = {'bytes': 123, 'sha256': 'c' * 64}
        with TemporaryDirectory() as tmp, patch.object(preflight_r51, 'WORK', Path(tmp)), \
                patch.object(preflight_r51, 'baseline', side_effect=lambda: ({}, {'system_a': previous}, 'r50')):
            path = Path(tmp) / 'r51-card-trial/system-verification.json'
            path.parent.mkdir()
            valid = preflight_r51.expected_report(previous, True)
            for invalid in (preflight_r51.expected_report(previous, False), valid | {'mounted_readback': 1},
                            valid | {'modified_paths': [stage.EXT]}, valid | {'payload_sha256': {}},
                            valid | {'baseline': {}}, valid | {'sha256': 'e' * 64}):
                path.write_text(json.dumps(invalid))
                with self.assertRaises(ValueError):
                    build_dsu.r51_inputs()
            path.write_text(json.dumps(valid))
            images, verified, name = build_dsu.r51_inputs()
            self.assertEqual(images['system'], path.with_name('system.img'))
            self.assertEqual(verified['system_a'], valid)
            self.assertTrue(name.endswith('-r51-card-sim-touch-trial.zip'))

    @unittest.skipIf(os.geteuid() == 0, '试装包入口不接受 root')
    def test_readback_before_pack(self):
        for existing in (False, True):
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                shutil.copyfile('build_dsu_r51.sh', root / 'build_dsu_r51.sh')
                source = 'trial' if existing else 'preflight'
                image = Path(f'work/dsu/r51-card-{source}/system.img')
                (root / image).parent.mkdir(parents=True)
                (root / image).touch()
                result = subprocess.run(['bash', '-c', '''
                    python3() { return 0; }
                    fsck.erofs() { echo "fsck $*"; }
                    bash() { echo "readback $*"; return 71; }
                    source ./build_dsu_r51.sh
                '''], cwd=root, capture_output=True, text=True)
                self.assertEqual(result.returncode, 71, result.stderr)
                self.assertEqual(result.stdout.splitlines(), [f'fsck --extract {image}',
                    f'readback verify_dsu_r18.sh system r51-card work/dsu/r50-tree-trial/system.img {image}'])


@unittest.skipUnless(stage.IMAGE.is_file() and shutil.which('dexdump'), '需 r50 镜像与 DEX 工具')
class CardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jar = stage.read(stage.IMAGE, stage.EXT)
        cls.tree = stage.read(stage.IMAGE, stage.TREE)
        cls.result = stage.patch_jar(cls.jar)
        cls.old, cls.before = disassemble(cls.jar)
        cls.new, cls.after = disassemble(cls.result)

    def test_same_slot_records(self):
        for slot in (0, 1):
            fields = READY | {'mSlotId': slot}
            for method, old, new in [('getRecordFlag', 0x7a, 0x7f), ('getImsi', None, 'test'),
                                     ('getMccmnc', None, '00102')]:
                self.assertEqual(execute(self.before, method, fields, True), old)
                self.assertEqual(execute(self.after, method, fields, True), new)
                self.assertEqual(execute(self.after, method, fields, False), new)

    def test_all_guard_combinations(self):
        changed = []
        for hint, gsm, cdma, valid, ci, cm, gi, gm, ic, loaded in product([False, True], repeat=10):
            fields = dict(READY, mHasGsmMode=gsm, mHasCDMAMode=cdma, mIsCDMAValid=valid,
                          mCImsi='c' if ci else None, mCMccmnc='00103' if cm else None,
                          mGImsi='test' if gi else None, mGMccmnc='00102' if gm else None,
                          mIccid='test-card' if ic else None, mRecordFlag=0x7a if loaded else 0x3a)
            if execute(self.before, 'isCDMAValid', fields, hint) != execute(self.after, 'isCDMAValid', fields, hint):
                changed.append((hint, fields))
            self.assertEqual(execute(self.after, 'isCDMAValid', dict(fields, mIsSingleModeCdmaCard=True), hint), 1)
        self.assertEqual(changed, [(True, READY)])

    def test_exact_flags_and_gcf(self):
        for flags in range(256):
            self.assertEqual(execute(self.after, 'isCDMAValid', dict(READY, mRecordFlag=flags), True), flags != 0x7a)
        gcf = dict(READY, mHasCDMAMode=True, mGMccmnc='00101')
        self.assertEqual(execute(self.before, 'isCDMAValid', gcf, True), 0)
        self.assertEqual(execute(self.after, 'isCDMAValid', gcf, True), 0)

    def test_dex_scope(self):
        self.assertEqual(len(self.old), len(self.new))
        restored = bytearray(self.new)
        for start, end in [(8, 32), (0x4ef02, 0x4ef40), (0x4efc0, 0x4efc2)]:
            restored[start:end] = self.old[start:end]
        self.assertEqual(restored, self.old)
        self.assertEqual(self.before['isCDMAValid'][0x64], ['return', 'v1'])
        self.assertEqual(self.after['isCDMAValid'][0x64], ['goto', '0006'])
        self.assertEqual(stage.patch_tree(self.tree), stage.metadata(self.result))

    def test_preflight_baseline(self):
        self.assertEqual(preflight_r51.baseline()[0]['system'], stage.IMAGE)
        for key in ('REPORT', 'SYSTEM_REPORT'):
            with patch.object(preflight_r51, key, '0' * 64), self.assertRaises(ValueError):
                preflight_r51.baseline()

    def test_reject_drift_and_reapplication(self):
        with self.assertRaises(ValueError):
            stage.patch_dex(self.new)
        with self.assertRaises(ValueError):
            stage.patch_jar(self.result)
        with self.assertRaises(ValueError):
            stage.patch_tree(self.tree[:-1])
        with self.assertRaises(ValueError):
            stage.system_plan('r50-tree')
        with self.assertRaises(ValueError):
            stage.stage_system(stage.IMAGE, stage.IMAGE)
        with self.assertRaises(ValueError):
            stage.check_payloads(stage.IMAGE)

    def test_stage_and_check(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            old, new = root / 'old.tar', root / 'new.tar'
            entries = {stage.EXT: self.jar, stage.TREE: self.tree}
            for omit in (*entries, None):
                with tarfile.open(old, 'w') as archive:
                    for directory in ('.', 'system', 'system/framework'):
                        entry = tarfile.TarInfo(directory)
                        entry.type = tarfile.DIRTYPE
                        entry.mode = 0o755
                        archive.addfile(entry)
                    for path, data in entries.items():
                        if path != omit:
                            entry = tarfile.TarInfo('./' + path)
                            entry.size = len(data)
                            archive.addfile(entry, BytesIO(data))
                if omit:
                    with self.assertRaisesRegex(ValueError, 'Missing TAR entry'):
                        stage.stage_system(old, new)
                    self.assertFalse(new.exists())
            stage.stage_system(old, new)
            before, after = root / 'before', root / 'after'
            for path, dest in [(old, before), (new, after)]:
                with tarfile.open(path) as archive:
                    archive.extractall(dest, filter='data')
            report = verify_paths('system', before, after, stage.RELEASE)
            self.assertEqual(report['modified_paths'], sorted(entries))
            self.assertEqual(report['payload_sha256'], stage.PINS)
            (after / stage.TREE).write_bytes(self.tree)
            with self.assertRaises(ValueError):
                verify_paths('system', before, after, stage.RELEASE)
