import hashlib
import io
from pathlib import Path
import shutil
import struct
import subprocess
import unittest
from unittest.mock import patch
from zipfile import ZipFile
import zlib

import r46_brightness as brightness


# r45 classes.dex:0x34a938，含写库前的精度判断和两次换算。
HANDLER = bytes.fromhex('5504e33d150580403804590071207261b0000a0b711022120b000a00')
IMAGE = Path(__file__).parent / 'work/dsu/r45/system.img'


class AutoBrightnessTests(unittest.TestCase):
    def test_r45_auto_brightness_float_not_clipped(self):
        code = bytearray(HANDLER)
        brightness._patch_auto_db(code)
        self.assertEqual(code[:8], HANDLER[:8])
        self.assertEqual(code[12:], HANDLER[12:])
        # 复现面板节点缺失时的 v4 == 0，按分支决定是否做万级换算。
        self.assertIn(code[8:12], (bytes.fromhex('38045900'), bytes(4)))
        for level in (0.45572832, 0.4752436, 0.8, 1.0):
            value = level * 10000
            if code[8:12] == bytes(4):
                value = (value / 10000) * 255
            self.assertAlmostEqual(min(value / 255, 1.0), level)

    def test_handler_must_be_unique_and_exact(self):
        for bad in (HANDLER[:-1], HANDLER * 2):
            with self.assertRaises(ValueError):
                brightness._patch_auto_db(bytearray(bad))

    def test_rejects_unknown_jar(self):
        with self.assertRaisesRegex(ValueError, '源文件 SHA-256'):
            brightness.patch_brightness(b'wrong jar')

    @unittest.skipUnless(IMAGE.is_file() and shutil.which('dump.erofs'), '需 r45 镜像与 dump.erofs')
    def test_r45_jar_only_changes_db_branch_and_checksums(self):
        path = 'system/framework/services-magic.jar'
        source, target, transform = brightness.PATCHES[path]
        original = subprocess.check_output(['dump.erofs', '--cat', f'--path=/{path}', IMAGE])
        self.assertEqual(hashlib.sha256(original).hexdigest(), source)
        result = transform(original)
        self.assertEqual(hashlib.sha256(result).hexdigest(), target)
        with ZipFile(io.BytesIO(result)) as jar:
            self.assertIsNone(jar.testzip())
            dex = jar.read('classes.dex')
            central = jar.start_dir
        self.assertEqual(dex[12:32], hashlib.sha1(dex[32:]).digest())
        self.assertEqual(dex[8:12], struct.pack('<I', zlib.adler32(dex[12:])))
        self.assertEqual(result[14:18], struct.pack('<I', zlib.crc32(dex)))
        branch = 44 + 0x34a940
        self.assertEqual(original[branch:branch + 4], bytes.fromhex('38045900'))
        self.assertEqual(result[branch:branch + 4], bytes(4))
        restored = bytearray(result)
        for offset, size in ((14, 4), (44 + 8, 24), (branch, 4), (central + 16, 4)):
            restored[offset:offset + size] = original[offset:offset + size]
        self.assertTrue(restored == original)
        with patch.object(brightness, 'TARGET_SHA256', '0' * 64):
            with self.assertRaisesRegex(ValueError, '目标文件 SHA-256'):
                transform(original)
