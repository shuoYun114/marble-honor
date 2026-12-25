"""真实 r55 DEX 回读，加上新旧双击请求顺序和慢服务的宿主对照。"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

import marble_touch_guard as old
import marble_touch_serial as serial
from stage_r50_system import WORK, read
from test_r49_doubletap import methods


class SerialTests(TestCase):
    def test_slow_hal_and_reordering(self):
        for version, source in [('old', old.HERE), ('new', serial.HERE)]:
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                for stub in serial.STUBS:
                    text = stub.read_text()
                    if stub.name == 'ActivityManager.java':
                        text = text.replace('public static int current;',
                            'public static volatile int current; public static volatile Runnable beforeRead;')
                        text = text.replace('return current;', 'if (beforeRead != null) beforeRead.run(); return current;')
                    if stub.name == 'HwBinder.java':
                        text = text.replace('public static int calls;',
                            'public static volatile int calls; public static volatile Runnable beforeGet;')
                        text = text.replace('calls++;','calls++; Runnable hook = beforeGet; if (hook != null) hook.run();')
                    (root / stub.name).write_text(text)
                subprocess.run(['javac', '--release', '11', '-d', root, source / 'MarbleTouch.java',
                                serial.HERE / 'SerialTest.java', *root.glob('*.java')],check=True)
                cases = ['order','slow']
                if version == 'new':
                    cases.extend(('lookup','switch','failure','cancel','unknown','supersede','settings',
                                  'boot_retry','boot_exception','boot_invalid','boot_switch',
                                  'boot_supersede','boot_pending','retry_unreadable',
                                  'boot_initial','boot_initial_failed','boot_user_settings','boot_user_lookup'))
                with ThreadPoolExecutor(max_workers=5) as pool:
                    jobs = {case:pool.submit(subprocess.run, ['java','-ea','-cp',tmp,
                            'com.android.server.policy.SerialTest',version,case],check=True,timeout=12) for case in cases}
                    for case,job in jobs.items():
                        with self.subTest(version=version,case=case): job.result()

    def test_r55_image_and_callers(self):
        data = read(WORK/'r55-recovery-trial/system.img', serial.PATH)
        jar = serial.patch(data)
        self.assertEqual(sha256(jar).hexdigest(),serial.TARGET)
        with ZipFile(BytesIO(data)) as original, ZipFile(BytesIO(jar)) as new, TemporaryDirectory() as tmp:
            self.assertEqual(original.namelist(),new.namelist())
            self.assertIsNone(new.testzip())
            self.assertEqual([k for k in original.namelist() if original.read(k)!=new.read(k)],['classes.dex'])
            path = Path(tmp) / 'touch.dex'
            path.write_bytes(new.read('classes.dex'))
            code = methods(path)
            manual = code['.setEasyWakeUpFlag']
            self.assertIn('com.hihonor.permission.EASY_WAKE_UP', manual)
            self.assertLess(manual.index('enforceCallingPermission'), manual.index('MarbleTouch;.manual:'))
            self.assertIn('0022: iget-object v0, v3, Lcom/android/server/policy/EasyWakeUpManager;.mContext:', manual)
            self.assertIn('0024: invoke-static {v0, v4}, Lcom/android/server/policy/MarbleTouch;.manual:(Landroid/content/Context;I)V', manual)
            self.assertEqual([m for m,v in code.items() if 'MarbleTouch;.manual:' in v], ['.setEasyWakeUpFlag'])
            self.assertIn('setGestureValue:', code['.saveTouchPointNodePath'])
            self.assertIn('setGestureValue:', code['.-$$Nest$mstartCountdownIfPossible'])
            self.assertIn('MarbleTouch;.apply:',code['.setGestureValue'])
            receiver = code['$1.onReceive']
            self.assertIn('BOOT_COMPLETED', code['.registerBroadcastReceiver'])
            self.assertIn('BOOT_COMPLETED', receiver)
            self.assertIn('0015: if-eqz v1, 001d', receiver)
            self.assertIn('0017: if-eqz v4, 0068', receiver)
            self.assertIn('0019: invoke-static {v4}, Lcom/android/server/policy/MarbleTouch;.restore:(Landroid/content/Context;)V', receiver)
            self.assertIn('001c: return-void', receiver)
            self.assertNotIn('getIntForUser:', receiver)
            self.assertEqual([m for m,v in code.items() if 'MarbleTouch;.restore:' in v], ['$1.onReceive'])
            self.assertIn('001d: const-string v1, "com.hihonor.android.cover.STATE"', receiver)
            self.assertIn('turnOffSensorListener:', receiver)
            self.assertIn('0056: const-string v4, "android.intent.action.USER_SWITCHED"', receiver)
            self.assertIn('updateEasyWakeSwitchStatus:', receiver)
            self.assertIn('0068: return-void', receiver)
            self.assertIn('setGestureValue:',code['.resetDoubleTouchState'])
        for invalid in (data[:-1],jar):
            with self.assertRaises(ValueError): serial.patch(invalid)
