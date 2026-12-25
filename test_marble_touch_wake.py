"""在相同 Android 桩上回放手动下发失败和写库延迟，并复用两轮已有用例。"""
from pathlib import Path
import subprocess
from unittest.mock import patch

import test_marble_touch_pending as pending_tests

HERE = Path(__file__).resolve().parent / 'touch-wake'
SOURCE = HERE / 'MarbleTouch.java'


class WakeTests(pending_tests.PendingTests):
    @classmethod
    def setUpClass(cls):
        with patch.object(pending_tests, 'SOURCE', SOURCE):
            super().setUpClass()
        subprocess.run(['javac', '--release', '11', '-cp', cls.root, '-d', cls.root,
                        HERE / 'WakeTest.java'], check=True)

    def test_late_commit(self):
        self.replay('WakeTest', ('enable', 'disable'))

    def test_never_send_unconfirmed(self):
        self.replay('WakeTest', ('unchanged', 'switch', 'superseded'))
