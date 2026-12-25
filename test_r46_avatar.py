"""头像任务的宿主逻辑和真实 DEX 回读，不运行手机应用。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import shutil
from struct import unpack_from
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from prepare_dsu_r18 import WORK
import r46_avatar as avatar
from r46_freezer import patch_freezer

TOOLS = Path(__file__).resolve().parent / 'avatar-r46'
IMAGE = WORK / 'r45/system.img'
REQUIRED = ('javac', 'java', 'dump.erofs', 'dexdump', 'd8')


class AvatarTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('javac') and shutil.which('java'), '需本地 JDK')
    def test_avatar_job_only(self):
        with TemporaryDirectory() as tmp:
            subprocess.run(['javac', '--release', '11', '-d', tmp, TOOLS / 'JobServiceContext.java',
                            *sorted((TOOLS / 'stubs').glob('*.java')), TOOLS / 'AvatarTest.java'], check=True)
            result = subprocess.run(['java', '-cp', tmp, 'com.android.server.job.AvatarTest'],
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(IMAGE.is_file() and all(map(shutil.which, REQUIRED)) and avatar.JADX.is_file(),
                         '需 r45 镜像、JDK、JADX 和 Android 构建工具')
    def test_job_hook_and_archive(self):
        original = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + avatar.PATH, IMAGE])
        candidate = avatar.patch_avatar(original)
        self.assertEqual(sha256(candidate).hexdigest(), avatar.TARGET)
        with ZipFile(BytesIO(patch_freezer(original))) as before, ZipFile(BytesIO(candidate)) as after:
            self.assertIsNone(after.testzip())
            self.assertEqual(before.namelist(), after.namelist())
            self.assertEqual([key for key in before.namelist() if before.read(key) != after.read(key)],
                             ['classes2.dex'])
            for entry in after.infolist():
                if entry.filename.endswith('.dex'):
                    start = entry.header_offset + 30 + sum(unpack_from('<HH', candidate, entry.header_offset + 26))
                    self.assertEqual(start % 4, 0)
            payload = after.read('classes2.dex')
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'classes2.dex'
            path.write_bytes(payload)
            with subprocess.Popen(['dexdump', '-d', path], stdout=subprocess.PIPE, text=True,
                                  errors='replace') as proc:
                body = []
                active = False
                for line in proc.stdout:
                    if '|[' in line:
                        active = 'JobServiceContext.handleOpTimeoutLocked:()V' in line
                    elif active and '|' in line:
                        body.append(line.partition('|')[2].strip())
            self.assertEqual(proc.returncode, 0)
        index, = [i for i, op in enumerate(body) if 'marbleAvatarStopReason:' in op]
        self.assertIn('shouldStopRunningJobLocked:', body[index - 2])
        self.assertIn('move-result-object v1', body[index - 1])
        self.assertIn('invoke-direct {v10, v1}', body[index])
        self.assertIn('move-result-object v1', body[index + 1])
        self.assertIn('if-eqz v1, 013d', body[index + 2])
        stop, = [i for i, op in enumerate(body) if i > index and 'sendStopMessageLocked:' in op]
        self.assertIn('setStopReason:', body[stop - 1])
        self.assertIn('return-void', body[stop + 1])
        self.assertTrue(body[stop + 2].startswith('013d:'))
