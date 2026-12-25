"""头像下载任务续跑窗口，独立于 r46 的历史候选。"""
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from prepare_dsu_r18 import WORK
import r47_avatar
from stage_r47_system import patch_battery

IMAGE = WORK / 'r46-compat-trial/system.img'

HERE = Path(__file__).resolve().parent / 'avatar-r47'
BASE = HERE.parent / 'avatar-r46'


@unittest.skipUnless(shutil.which('javac') and shutil.which('java'), '需本机 JDK')
class AvatarWindowTests(unittest.TestCase):
    @unittest.skipUnless(IMAGE.is_file() and r47_avatar.JADX.is_file() and
                         all(map(shutil.which, ('d8', 'dexdump', 'dump.erofs'))), '需 r46 镜像和 DEX 工具')
    def test_real_release(self):
        src = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + r47_avatar.PATH, IMAGE])
        out = r47_avatar.patch(src)
        with ZipFile(BytesIO(patch_battery(src))) as old, ZipFile(BytesIO(out)) as new:
            self.assertIsNone(new.testzip())
            self.assertEqual(old.namelist(), new.namelist())
            self.assertEqual([p for p in old.namelist() if old.read(p) != new.read(p)], ['classes2.dex'])
        for bad in (src[:-1], out):
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                r47_avatar.patch(bad)

    def test_progress_window(self):
        with TemporaryDirectory() as tmp:
            subprocess.run(['javac', '--release', '11', '-d', tmp, HERE / 'JobServiceContext.java',
                            HERE / 'SystemClock.java', *sorted((BASE / 'stubs').glob('*.java')),
                            BASE / 'AvatarTest.java', HERE / 'ProgressTest.java'], check=True)
            for test in ('AvatarTest', 'ProgressTest'):
                result = subprocess.run(['java', '-cp', tmp, 'com.android.server.job.' + test],
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
