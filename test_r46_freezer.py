"""在 r45 原始 services.jar 上检查 r46 的冻结分支和原位校验。"""

import hashlib
import io
from pathlib import Path
import shutil
import struct
import subprocess
import unittest
from zipfile import ZipFile
import zlib

from r46_freezer import PATCHES


class FreezerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = 'system/framework/services.jar'
        image = Path(__file__).resolve().parent / 'work/dsu/r45/system.img'
        if not image.is_file() or not shutil.which('dump.erofs'):
            raise unittest.SkipTest('需 r45 镜像和 dump.erofs')
        source, target, patch = PATCHES[path]
        cls.source = source
        cls.target = target
        cls.original = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + path, image])
        cls.patched = patch(cls.original)
        with ZipFile(io.BytesIO(cls.patched)) as jar:
            cls.dex = jar.read('classes.dex')

    def test_api_33_reaches_native_probe(self):
        # Freezer.<clinit>：if-lt 而非 if-le，保留 32 及以下回退，33 开始走 JNI。
        limit, branch, offset = struct.unpack_from('<HHH', self.dex, 0x3de692)
        self.assertEqual((limit, branch, offset), (33, 0x2034, 3))
        self.assertEqual(self.dex[0x3de60e:0x3de618], bytes.fromhex('7100 ce93 0000 0a01 0f01'))

    def test_pg_connection_is_opt_in(self):
        # getBoolean 仍读取 msc.ams.enable_hn_frozen_app_service，默认参数改为 v1(false)。
        self.assertEqual(self.dex[0x3cfa3a:0x3cfa40], bytes.fromhex('7120 c142 1000'))

    def test_enabling_freezer_does_not_force_pg_proxy(self):
        self.assertEqual(self.dex[0x3cfbac:0x3cfbb0], bytes.fromhex('5c62 0d5e'))
        self.assertEqual(self.dex[0x3d0ff8:0x3d0ffc], bytes(4))
        self.assertEqual(self.dex[0x3d082c:0x3d0830], bytes.fromhex('5c23 0d5e'))

    def test_integrity_and_only_intended_changes(self):
        self.assertEqual(hashlib.sha256(self.original).hexdigest(), self.source)
        self.assertEqual(hashlib.sha256(self.patched).hexdigest(), self.target)
        self.assertEqual(hashlib.sha1(self.dex[32:]).digest(), self.dex[12:32])
        self.assertEqual(zlib.adler32(self.dex[12:]), struct.unpack_from('<I', self.dex, 8)[0])
        with ZipFile(io.BytesIO(self.patched)) as jar:
            self.assertIsNone(jar.testzip())
            central = jar.start_dir
        # r45 首项 classes.dex 从 44 起始。仅允许两处 CRC、DEX 摘要和三条指令变化。
        restored = bytearray(self.patched)
        for start, length in ((14, 4), (central + 16, 4), (44 + 8, 24),
                              (44 + 0x3de694, 1), (44 + 0x3cfa3e, 1), (44 + 0x3d0ff8, 4)):
            restored[start:start + length] = self.original[start:start + length]
        self.assertTrue(restored == self.original)

    def test_reject_drift_and_reapplication(self):
        patch = PATCHES['system/framework/services.jar'][2]
        for data in (self.original[:-1], self.patched):
            with self.assertRaises(ValueError):
                patch(data)
