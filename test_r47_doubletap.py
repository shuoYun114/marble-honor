"""从 r46 实际 JAR 检查双击开关的注册、回调和原有权限。"""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from prepare_dsu_r18 import WORK
import r47_doubletap as touch


def read_source():
    if 'MARBLE_R46_MAGIC' in os.environ:
        return Path(os.environ['MARBLE_R46_MAGIC']).read_bytes()
    image = WORK / 'r46-compat-trial/system.img'
    if not image.is_file():
        raise unittest.SkipTest('需 r46-compat 镜像或 MARBLE_R46_MAGIC')
    return subprocess.check_output(['dump.erofs', '--cat', '--path=/' + touch.PATH, image])


@unittest.skipUnless(shutil.which('dexdump') and touch.JADX.is_file(), '需 dexdump 与 JADX')
class GestureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = read_source()
        cls.after = touch.patch(cls.source)
        with ZipFile(BytesIO(cls.after)) as jar, TemporaryDirectory() as tmp:
            dex = Path(tmp) / 'classes.dex'
            dex.write_bytes(jar.read('classes.dex'))
            subprocess.run(['dexdump', '-c', dex], check=True, capture_output=True)
            cls.methods = {}
            with subprocess.Popen(['dexdump', '-d', dex], stdout=subprocess.PIPE,
                                  text=True, errors='replace') as proc:
                current = None
                for line in proc.stdout:
                    op = line.partition('|')[2].strip()
                    if op.startswith('['):
                        current = None
                        if 'com.android.server.policy.EasyWakeUpManager.' in op:
                            current = op.split('EasyWakeUpManager.')[1].split(':')[0]
                            cls.methods[current] = []
                    elif current and op:
                        cls.methods[current].append(op)
            if proc.returncode:
                raise ValueError('反汇编失败')

    def test_switch_always_observed(self):
        body = '\n'.join(self.methods['registerAutoCloseService'])
        self.assertLess(body.index('wakeup_double_switch_state'), body.index('if-eqz'))
        self.assertLess(body.index('registerContentObserver:'), body.index('if-eqz'))
        self.assertLess(body.index('if-eqz'), body.index('double_click_auto_close'))
        self.assertEqual(body.count('registerContentObserver:'), 2)

    def test_setting_reaches_hal_without_countdown(self):
        body = '\n'.join(self.methods['-$$Nest$mstartCountdownIfPossible'])
        self.assertIn('setGestureValue:', body)
        self.assertLess(body.index('wakeup_double_switch_state'), body.index('getIntForUser:'))
        self.assertIn('#int -2 ', body)
        self.assertLess(body.index('setGestureValue:'), body.index('mIsSupportDoubleClickAutoClose:'))
        self.assertLess(body.index('if-eqz'), body.index('startCountdownIfPossible:'))
        self.assertNotIn('putIntForUser:', body)

    def test_restore_prefers_explicit_switch(self):
        body = '\n'.join(self.methods['saveTouchPointNodePath'])
        self.assertIn('wakeup_double_switch_state', body)
        self.assertLess(body.index('getIntForUser:'), body.index('setGestureValue:'))
        self.assertIn('readDatabaseItems:', body)
        self.assertIn('shouldResetTouchValue:', body)

    def test_preserve_permission_and_hal(self):
        entry = '\n'.join(self.methods['setEasyWakeUpFlag'])
        self.assertLess(entry.index('enforceCallingPermission:'), entry.index('setGestureValue:'))
        body = '\n'.join(self.methods['setGestureValue'])
        self.assertIn('ITouchFeature', body)
        self.assertIn('IHwBinder;.transact:', body)
        self.assertNotIn('FileOutputStream', body)

    def test_other_methods_unchanged(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            before, after = root / 'before.dex', root / 'after.dex'
            for content, dest in ((self.source, before), (self.after, after)):
                with ZipFile(BytesIO(content)) as jar:
                    dest.write_bytes(jar.read('classes.dex'))
            subprocess.run(['javac', '-cp', touch.JADX, '-d', root, touch.TOOLS / 'CheckTouch.java',
                            touch.HERE / 'CheckObserver.java'], check=True)
            subprocess.run(['java', '-Xmx1g', '-cp', f'{touch.JADX}:{root}', 'CheckObserver',
                            before, after], check=True)

    def test_archive(self):
        self.assertEqual(sha256(self.after).hexdigest(), touch.TARGET)
        with ZipFile(BytesIO(self.source)) as before, ZipFile(BytesIO(self.after)) as after:
            self.assertIsNone(after.testzip())
            self.assertEqual(before.namelist(), after.namelist())
            self.assertEqual([p for p in before.namelist() if before.read(p) != after.read(p)], ['classes.dex'])
        for bad in (self.after, self.source[:-1]):
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                touch.patch(bad)
