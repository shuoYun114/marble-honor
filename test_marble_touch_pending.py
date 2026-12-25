"""回放 r58 双击手动下发、开机补读和切用户交错，回读候选 JAR。"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

import marble_touch_pending as candidate
from marble_touch_pending import HERE, serial
from stage_r50_system import read
from test_r49_doubletap import methods

SOURCE = HERE / 'MarbleTouch.java'


class PendingTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory(dir=HERE)
        cls.addClassCleanup(tmp.cleanup)
        cls.root = root = Path(tmp.name)
        for stub in serial.STUBS:
            text = stub.read_text()
            if stub.name == 'ActivityManager.java':
                text = text.replace('public static int current;',
                                    'public static volatile int current; public static volatile Runnable beforeRead, afterRead;')
                text = text.replace('return current;', '''if (beforeRead != null) beforeRead.run();
                    int id = current; if (afterRead != null) afterRead.run(); return id;''')
            if stub.name == 'HwBinder.java':
                text = text.replace('public static int calls;',
                                    'public static volatile int calls; public static volatile Runnable beforeGet;')
                text = text.replace('calls++;', 'calls++; Runnable hook = beforeGet; if (hook != null) hook.run();')
            if stub.name == 'Settings.java':
                text = text.replace('public static int setting;', 'public static volatile int setting;')
            (root / stub.name).write_text(text)
        subprocess.run(['javac', '--release', '11', '-d', root, SOURCE, HERE / 'PendingTest.java',
                        serial.HERE / 'SerialTest.java', *root.glob('*.java')], check=True)

    def replay(self, harness, cases, *args):
        command = ['java', '-ea', '-cp', self.root, 'com.android.server.policy.' + harness, *args]
        with ThreadPoolExecutor(max_workers=5) as pool:
            jobs = {case: pool.submit(subprocess.run, [*command, case], timeout=12,
                                      capture_output=True, text=True) for case in cases}
            for case, job in jobs.items():
                with self.subTest(case=case):
                    result = job.result()
                    self.assertEqual(result.returncode, 0, result.stderr)

    def test_pending(self):
        self.replay('PendingTest', ('lookup', 'transact', 'unknown', 'owner_lookup', 'owner_same',
                                    'supersede', 'switch_again', 'retry', 'retry_changed', 'retry_active'))

    def test_switch_and_budget(self):
        self.replay('PendingTest', ('switch_back', 'observer', 'restore_slow', 'restore_superseded',
                                    'budget_same', 'budget_switch', 'retry_inflight',
                                    'budget_late_same', 'budget_late_switch'))

    def test_existing_scenarios(self):
        self.replay('SerialTest', ('order', 'slow', 'lookup', 'switch', 'failure', 'cancel', 'unknown',
                                   'supersede', 'settings', 'boot_retry', 'boot_exception', 'boot_invalid',
                                   'boot_switch', 'boot_supersede', 'boot_pending', 'retry_unreadable',
                                   'boot_initial', 'boot_initial_failed', 'boot_user_settings', 'boot_user_lookup'), 'new')


class ImageTests(TestCase):
    def test_r58_and_callers(self):
        source = read(candidate.IMAGE, candidate.PATH)
        result = candidate.patch(source)
        self.assertEqual(sha256(source).hexdigest(), serial.TARGET)
        self.assertEqual(sha256(result).hexdigest(), candidate.TARGET)
        with ZipFile(BytesIO(source)) as before, ZipFile(BytesIO(result)) as after, TemporaryDirectory(dir=HERE) as tmp:
            self.assertIsNone(after.testzip())
            self.assertEqual(before.namelist(), after.namelist())
            self.assertEqual([p for p in before.namelist() if before.read(p) != after.read(p)], ['classes.dex'])
            dex = Path(tmp) / 'classes.dex'
            dex.write_bytes(before.read(dex.name))
            original = methods(dex)
            dex.write_bytes(after.read(dex.name))
            self.assertEqual(sha256(dex.read_bytes()).hexdigest(), candidate.DEX_TARGET)
            self.assertEqual(methods(dex), original)
            manual = original['.setEasyWakeUpFlag']
            self.assertIn('com.hihonor.permission.EASY_WAKE_UP', manual)
            self.assertLess(manual.index('enforceCallingPermission:'), manual.index('MarbleTouch;.manual:'))
            receiver = original['$1.onReceive']
            self.assertLess(receiver.index('BOOT_COMPLETED'), receiver.index('MarbleTouch;.restore:'))
            self.assertLess(receiver.index('USER_SWITCHED'), receiver.index('saveTouchPointNodePath:'))
            self.assertIn('MarbleTouch;.apply:', original['.setGestureValue'])
            for name in ('.saveTouchPointNodePath', '.-$$Nest$mstartCountdownIfPossible', '.resetDoubleTouchState'):
                self.assertIn('setGestureValue:', original[name])
        for bad in (result, source[:-1]):
            with self.assertRaises(ValueError):
                candidate.patch(bad)
