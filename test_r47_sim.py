"""真实 r46 SIM 加载路径：锁卡、正常读取、厂商扩展初始化。"""
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from prepare_dsu_r18 import WORK
import r47_sim as sim

IMAGE = WORK / 'r46-compat-trial/system.img'


def read(path):
    return subprocess.check_output(['dump.erofs', '--cat', '--path=/' + path, IMAGE])


def methods(data):
    result = {}
    with TemporaryDirectory() as tmp, ZipFile(BytesIO(data)) as jar:
        dex = Path(tmp) / 'classes.dex'
        dex.write_bytes(jar.read('classes.dex'))
        subprocess.run(['dexdump', '-c', dex], check=True, capture_output=True)
        with subprocess.Popen(['dexdump', '-d', dex], stdout=subprocess.PIPE,
                              text=True, errors='replace') as proc:
            current = None
            for line in proc.stdout:
                op = line.partition('|')[2].strip()
                if op.startswith('['):
                    current = None
                    for name in ('SIMRecords.fetchSimRecords:', 'SIMRecords.onLocked:',
                                 'HwSIMRecords.<init>:', 'SIMRecords.handleMessage:'):
                        if '.uicc.' + name in op:
                            current = result[name] = []
                elif current is not None and op:
                    current.append(op)
        if proc.returncode:
            raise ValueError('无法读取 SIM 代码')
    return result


@unittest.skipUnless(IMAGE.is_file() and shutil.which('dump.erofs') and shutil.which('dexdump'), '需 r46 镜像')
class SimTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.after = {p: sim.patch_jar(p, read(p)) for p in (sim.SIM, sim.EXT)}
        cls.ops = {k: v for data in cls.after.values() for k, v in methods(data).items()}

    def test_framework_routes_to_ef(self):
        for name, branch, target in [('SIMRecords.fetchSimRecords:', '002e', '003a'),
                                     ('SIMRecords.onLocked:', '000e', '001a')]:
            with self.subTest(name=name):
                body = self.ops[name]
                jump, = [op for op in body if op.startswith(branch + ':')]
                self.assertIn('goto/16 ' + target, jump)
                index, = [i for i, op in enumerate(body) if op.startswith(target + ':')]
                self.assertIn('mFh:', body[index])
                self.assertIn('#int 12258 ', body[index + 1])
                self.assertIn('obtainMessage:', body[index + 2])
                self.assertIn('loadEFTransparent:', body[index + 4])
                self.assertIn('mRecordsToLoad:', body[index + 5])
                self.assertIn('mRecordsToLoad:', body[index + 7])

    def test_constructor_routes_to_ef(self):
        body = '\n'.join(self.ops['HwSIMRecords.<init>:'])
        self.assertNotIn(';.getICCID:', body)
        self.assertIn('IccFileHandlerEx;.loadEFTransparent:', body)
        self.assertIn('#int 12258 ', body)
        self.assertIn('#int 4 ', body)
        self.assertEqual(body.count('addRecordsToLoadNum:'), 1)
        self.assertLess(body.index('loadEFTransparent:'), body.index('addRecordsToLoadNum:'))
        self.assertIn('onIccIdLoadedHw:', '\n'.join(self.ops['SIMRecords.handleMessage:']))
        self.assertIn('invoke-virtual {v1, v0, v2}', body)

    def test_byte_scope_and_metadata(self):
        for path, ranges in [(sim.SIM, [(0x309704, 4), (0x30dbb8, 4)]), (sim.EXT, [(0xf5c6c, 30)])]:
            src, dst = read(path), self.after[path]
            with ZipFile(BytesIO(src)) as before, ZipFile(BytesIO(dst)) as after:
                self.assertIsNone(after.testzip())
                self.assertEqual(before.namelist(), after.namelist())
                self.assertEqual([n for n in before.namelist() if before.read(n) != after.read(n)], ['classes.dex'])
                a, b = before.read('classes.dex'), bytearray(after.read('classes.dex'))
                for offset, length in [(8, 24), *ranges]:
                    b[offset:offset + length] = a[offset:offset + length]
                self.assertEqual(a, bytes(b))
            sidecar = path + sim.META
            original = read(sidecar)
            self.assertEqual(sim.metadata(src), original)
            self.assertEqual(sim.TRANSFORMS[sidecar](original), sim.metadata(dst))
            for key, bad in ((path, dst), (path, src[:-1]), (sidecar, original[:-1])):
                with self.assertRaisesRegex(ValueError, 'SHA-256'):
                    sim.TRANSFORMS[key](bad)
