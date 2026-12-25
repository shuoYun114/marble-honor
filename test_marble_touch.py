from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import marble_touch as touch
from stage_r50_system import WORK, read
from test_r49_doubletap import methods


class RecoveryTests(unittest.TestCase):
    def test_service_recovery_and_cancellation(self):
        with TemporaryDirectory() as tmp:
            subprocess.run(['javac', '--release', '11', '-d', tmp, touch.HERE / 'MarbleTouch.java',
                            touch.HERE / 'RetryTest.java', *touch.STUBS], check=True)
            subprocess.run(['java', '-ea', '-cp', tmp, 'com.android.server.policy.RetryTest'], check=True)

    def test_r51_jar(self):
        original = read(WORK / 'r51-card-trial/system.img', touch.PATH)
        result = touch.patch(original)
        for bad in (result, original[:-1]):
            with self.assertRaises(ValueError):
                touch.patch(bad)
        with ZipFile(BytesIO(original)) as before, ZipFile(BytesIO(result)) as after, TemporaryDirectory() as tmp:
            self.assertIsNone(after.testzip())
            self.assertEqual(before.namelist(), after.namelist())
            self.assertEqual([p for p in before.namelist() if before.read(p) != after.read(p)], ['classes.dex'])
            dex = Path(tmp) / 'gesture.dex'
            dex.write_bytes(after.read('classes.dex'))
            code = methods(dex)
            self.assertIn('enforceCallingPermission', code['.setEasyWakeUpFlag'])
            self.assertIn('MarbleTouch;.apply:', code['.setGestureValue'])
            self.assertIn('mHandler:', code['.setGestureValue'])
            self.assertIn('BOOT_COMPLETED', code['$1.onReceive'])
            self.assertIn('setGestureValue:', code['.resetDoubleTouchState'])
            self.assertIn('wakeup_double_switch_state', code['.registerAutoCloseService'])
