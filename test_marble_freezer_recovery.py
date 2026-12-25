"""执行每请求独立恢复的并发测试，并从最终 DEX 核对实际接线和异常路径。"""
from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

import marble_freezer_recovery as recovery
from stage_r53_system import IMAGE, read
from test_marble_freezer_toggle import decode


class RecoveryTests(TestCase):
    def test_concurrent_release(self):
        with TemporaryDirectory() as tmp:
            subprocess.run(['javac', '--release', '11', '-d', tmp, *recovery.STUBS,
                            recovery.HERE / 'MarblePause.java', recovery.HERE / 'PauseTest.java'], check=True)
            subprocess.run(['java', '-cp', tmp, 'com.android.server.am.PauseTest'], timeout=30, check=True)

    def test_release_wiring(self):
        source = read(IMAGE, recovery.PATH)
        jar = recovery.patch(source)
        with ZipFile(BytesIO(source)) as old, ZipFile(BytesIO(jar)) as new, TemporaryDirectory() as tmp:
            self.assertEqual(old.namelist(), new.namelist())
            self.assertEqual([name for name in old.namelist() if old.read(name) != new.read(name)], ['classes.dex'])
            path = Path(tmp) / 'classes.dex'
            path.write_bytes(new.read('classes.dex'))
            methods = decode(path)
        code = methods['dumpHeap']
        self.assertIn('checkCallingPermission:', code[4])
        self.assertIn('enforceDebuggable:', code[0x26])
        self.assertIn('ApplicationThreadDeferred;.marbleNativeThread:', code[0x30])
        self.assertEqual(code[0x34], code[0x38])
        self.assertEqual(code[0x34].split()[-1], code[0x24].split()[-1])
        self.assertIn('MarblePause;.<init>:', code[0x44])
        self.assertEqual(code[0x47], 'move-object v0, v11')
        self.assertIn('RemoteCallback;.<init>:', code[0x49])
        self.assertEqual(code[0x56], 'monitor-exit v1')
        self.assertIn('MarblePause;.begin:', code[0x60])
        self.assertIn('IApplicationThread;.dumpHeap:', code[0x63])
        self.assertIn((0x63, 0x66, '<any>', 0xb4), methods['dumpHeap_handlers'])
        self.assertEqual(code[0xb4], 'move-exception v11')
        self.assertIn('MarblePause;.run:', code[0xb6])
        self.assertEqual(code[0xb9], 'throw v11')
        self.assertFalse(any('enableFreezer:' in op for op in code.values()))
        for bad in (jar, source[:256]):
            with self.assertRaises(ValueError):
                recovery.patch(bad)
