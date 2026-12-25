"""以 r51 镜像核验 DEX，并在宿主上验证每次运行的四项进度窗口。"""
from hashlib import sha256
from io import BytesIO
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import marble_avatar as avatar
from prepare_dsu_r18 import WORK


IMAGE = WORK / 'r51-card-trial/system.img'


@unittest.skipUnless(shutil.which('javac') and shutil.which('java'), '需本机 JDK')
class AvatarProgressTests(unittest.TestCase):
    @unittest.skipUnless(IMAGE.is_file() and avatar.base.JADX.is_file() and
                         all(map(shutil.which, ('d8', 'dexdump', 'dump.erofs'))), '需 r51 镜像和 DEX 工具')
    def test_real_release(self):
        data = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + avatar.PATH, IMAGE])
        self.assertEqual(sha256(data).hexdigest(), avatar.SOURCE)
        result = avatar.patch(data)
        self.assertEqual(sha256(result).hexdigest(), avatar.TARGET)
        with ZipFile(BytesIO(data)) as old, ZipFile(BytesIO(result)) as new:
            self.assertIsNone(new.testzip())
            self.assertEqual(old.namelist(), new.namelist())
            self.assertEqual([p for p in old.namelist() if old.read(p) != new.read(p)], ['classes2.dex'])
            self.assertEqual(sha256(new.read('classes2.dex')).hexdigest(), avatar.DEX_TARGET)
        for bad in (data[:-1], result):
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                avatar.patch(bad)

    def test_progress_window(self):
        with TemporaryDirectory() as tmp:
            subprocess.run(['javac', '--release', '11', '-d', tmp, avatar.HERE / 'JobServiceContext.java',
                            avatar.CLOCK, *avatar.STUBS, avatar.HERE / 'AvatarProgressTest.java',
                            avatar.base.HERE / 'ProgressTest.java'], check=True)
            for case in ('stalled', 'work', 'zero', 'progress', 'invalid', 'filters'):
                with self.subTest(case=case):
                    subprocess.run(['java', '-cp', tmp, 'com.android.server.job.AvatarProgressTest', case], check=True)
            subprocess.run(['java', '-cp', tmp, 'com.android.server.job.ProgressTest'], check=True)
