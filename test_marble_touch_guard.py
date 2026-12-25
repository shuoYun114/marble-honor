"""核对 r53 真正的手势入口和双击重试，覆盖切换用户和设置服务异常。"""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

import marble_touch_guard as guard
from stage_r50_system import WORK, read
from test_r49_doubletap import methods


class TouchGuardTests(TestCase):
    def test_reproduce_and_guard(self):
        for version, source in [('old', guard.base.HERE), ('new', guard.HERE)]:
            with TemporaryDirectory() as tmp:
                subprocess.run(['javac', '--release', '11', '-d', tmp, source / 'MarbleTouch.java',
                                guard.HERE / 'GuardTest.java', guard.base.HERE / 'RetryTest.java',
                                *guard.STUBS], check=True)
                java = ['java', '-ea', '-cp', tmp]
                subprocess.run([*java, 'com.android.server.policy.RetryTest'], check=True)
                for scenario in ('recover', 'switch', 'cancel', 'persistent', 'supersede'):
                    with self.subTest(version=version, scenario=scenario):
                        subprocess.run([*java, 'com.android.server.policy.GuardTest', scenario, version], check=True)

    def test_image_and_entrypoints(self):
        original = read(WORK / 'r53-stability-trial/system.img', guard.PATH)
        result = guard.patch(original)
        self.assertEqual(sha256(result).hexdigest(), guard.TARGET)
        with ZipFile(BytesIO(original)) as before, ZipFile(BytesIO(result)) as after, TemporaryDirectory() as tmp:
            self.assertIsNone(after.testzip())
            self.assertEqual(before.namelist(), after.namelist())
            self.assertEqual([p for p in before.namelist() if before.read(p) != after.read(p)], ['classes.dex'])
            dex = Path(tmp) / 'gesture.dex'
            dex.write_bytes(after.read('classes.dex'))
            code = methods(dex)
            self.assertIn('enforceCallingPermission', code['.setEasyWakeUpFlag'])
            self.assertIn('MarbleTouch;.apply:', code['.setGestureValue'])
            self.assertIn('BOOT_COMPLETED', code['$1.onReceive'])
            self.assertIn('setGestureValue:', code['.resetDoubleTouchState'])
        for invalid in (original[:-1], result):
            with self.assertRaises(ValueError):
                guard.patch(invalid)
