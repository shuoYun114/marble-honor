"""检查 r48 的实际手势接收器及 r49 的开机重发行为。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from prepare_dsu_r18 import WORK
import r49_doubletap as touch

IMAGE = WORK / 'r48-blur-trial/system.img'
BOOT = 'android.intent.action.BOOT_COMPLETED'


def methods(dex):
    result = {}
    with subprocess.Popen(['dexdump', '-d', dex], stdout=subprocess.PIPE,
                          text=True, errors='replace') as proc:
        body = None
        for line in proc.stdout:
            op = line.partition('|')[2].strip()
            if op.startswith('['):
                body = None
                if 'com.android.server.policy.EasyWakeUpManager' in op:
                    body = result.setdefault(op.split('EasyWakeUpManager', 1)[1].split(':')[0], [])
            elif body is not None and op:
                body.append(op.split(' //')[0])
    if proc.returncode:
        raise ValueError('手势 DEX 反汇编失败')
    return {key: '\n'.join(value) for key, value in result.items()}


@unittest.skipUnless(IMAGE.is_file() and shutil.which('dexdump'), '需 r48 和 DEX 工具')
class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + touch.PATH, IMAGE])
        cls.after = touch.patch(cls.before)
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        for name, content in [('before', cls.before), ('after', cls.after)]:
            with ZipFile(BytesIO(content)) as jar:
                (cls.root / name).write_bytes(jar.read('classes.dex'))
        cls.code = methods(cls.root / 'after')

    def test_replay_after_boot(self):
        register = self.code['.registerBroadcastReceiver']
        receiver = self.code['$1.onReceive']
        self.assertIn(BOOT, register)
        self.assertIn(BOOT, receiver)
        self.assertIn('wakeup_double_switch_state', receiver)
        self.assertLess(receiver.index('getIntForUser:'), receiver.index('setGestureValue:'))
        self.assertEqual(receiver.count('setGestureValue:'), 1)

    def test_current_user_and_valid_values_only(self):
        receiver = self.code['$1.onReceive']
        self.assertIn('0015: if-eqz v1, 0035', receiver)
        self.assertIn('0035: const-string v1, "com.hihonor.android.cover.STATE"', receiver)
        replay = receiver.split(BOOT)[1].split('0035:')[0]
        self.assertIn('const/4 v2, #int -1', replay)
        self.assertIn('const/4 v5, #int -2', replay)
        self.assertIn('invoke-static {v0, v1, v2, v5}, Landroid/provider/Settings$Secure;.getIntForUser:', replay)
        self.assertIn('0025: move-result v0\n0026: if-ltz v0, 0080\n0028: const/4 v1, #int 1\n0029: if-gt v0, v1, 0080', replay)
        self.assertIn('invoke-virtual {v3, v1, v0}, Lcom/android/server/policy/EasyWakeUpManager;.setGestureValue:', replay)
        self.assertIn('0034: return-void', replay)
        self.assertIn('0080: return-void', receiver)
        for unexpected in ('putInt', 'getBooleanExtra', 'startCountdown', 'saveTouchPointNodePath'):
            self.assertNotIn(unexpected, replay)

    def test_original_paths_preserved(self):
        before = methods(self.root / 'before')
        self.assertEqual(set(before), set(self.code))
        self.assertEqual({name for name in before if before[name] != self.code[name]},
                         {'.registerBroadcastReceiver', '$1.onReceive'})
        register = self.code['.registerBroadcastReceiver']
        self.assertEqual(register.count('addAction:'), 3)
        for action in ('com.hihonor.android.cover.STATE', 'android.intent.action.USER_SWITCHED'):
            self.assertIn(action, register)
            self.assertIn(action, self.code['$1.onReceive'])
        for op in ('turnOffSensorListener:', 'saveTouchPointNodePath:', 'mupdateEasyWakeSwitchStatus:'):
            self.assertIn(op, self.code['$1.onReceive'])
        self.assertIn('enforceCallingPermission:', self.code['.setEasyWakeUpFlag'])
        self.assertIn('IHwBinder;.transact:', self.code['.setGestureValue'])

    def test_other_classes(self):
        parent = touch.HERE.parent
        subprocess.run(['javac', '-cp', touch.JADX, '-d', self.root,
                        parent / 'doubletap-r46/CheckTouch.java',
                        parent / 'doubletap-r47/CheckObserver.java',
                        touch.HERE / 'CheckReplay.java'], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{touch.JADX}:{self.root}', 'CheckReplay',
                        self.root / 'before', self.root / 'after'], check=True)

    def test_archive_and_hash(self):
        self.assertEqual(sha256(self.after).hexdigest(), touch.TARGET)
        with ZipFile(BytesIO(self.before)) as old, ZipFile(BytesIO(self.after)) as new:
            self.assertIsNone(new.testzip())
            self.assertEqual(old.namelist(), new.namelist())
            self.assertEqual([p for p in old.namelist() if old.read(p) != new.read(p)], ['classes.dex'])
        for bad in (self.after, self.before[:-1]):
            with self.assertRaises(ValueError):
                touch.patch(bad)
