"""在 r52 同步脚本上模拟息屏、唤醒和两路独立重试。"""
from hashlib import sha256
import subprocess
from unittest import TestCase
from unittest.mock import patch

import marble_idle_sync as idle
import test_marble_sync as harness
from stage_r50_system import WORK, read
from test_marble_sync_state import STUB


class IdleSyncTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = read(WORK / 'r52-daily-trial/system.img', idle.PATH)
        cls.script = idle.patch(cls.source)

    def simulate(self, ticks, extra):
        with patch.object(harness, 'SCRIPT', self.script):
            return harness.run(ticks, STUB + extra)

    def test_idle_states(self):
        for state in (1, 3, 4):
            with self.subTest(state=state):
                log = self.simulate(62, f'screen() {{ echo {state}; }}')
                self.assertEqual([t for t, _ in harness.events(log, 'user')], [0, 30, 60])
                self.assertEqual(harness.events(log, '0 get secure'), [(0, 'hw_screen_freq')])
                self.assertEqual(harness.events(log, '10 get secure'),
                                 [(30, 'hw_screen_freq'), (60, 'hw_screen_freq')])
                self.assertEqual(harness.events(log, harness.SF), [(0, '0'), (30, '0')])

    def test_wake_and_user_switch(self):
        log = self.simulate(7, r'''
screen() {
    case "$TICK" in
        1) echo 1 ;;
        2) printf '3\r\n' ;;
        3|4) echo 4 ;;
        *) echo 2 ;;
    esac
}
''')
        self.assertEqual([t for t, _ in harness.events(log, 'user')], [0, 5, 6])
        self.assertEqual(harness.events(log, harness.SF), [(0, '0'), (5, '0')])
        for key in ('min', 'peak'):
            self.assertIn(f'5 10 put system {key}_refresh_rate 60.0', log)

    def test_failed_or_unknown_state_polls_normally(self):
        log = self.simulate(10, '''
screen() {
    case "$TICK" in
        1|3|4) echo "$TICK"; return 1 ;;
        2|5|6) echo "$TICK" ;;
        7) echo ;;
        8) echo 0 ;;
        *) echo invalid ;;
    esac
}
''')
        self.assertEqual([t for t, _ in harness.events(log, 'user')], list(range(10)))

    def test_idle_does_not_delay_charge_or_unplug(self):
        log = self.simulate(20, '''
screen() { echo 3; }
plug() { if [ "$TICK" -ge 10 ]; then echo 0; else echo 1; fi; }
write_result() { [ "$1" != am ] || [ "$TICK" -lt 6 ] || [ "$TICK" -ge 15 ]; }
''')
        self.assertEqual([t for t, _ in harness.events(log, 'battery')], [0, 2, 4, 6, 8])
        self.assertEqual(harness.events(log, harness.BROADCAST),
                         [(0, '3'), (6, '3'), (8, '3'), (10, '0'), (18, '0')])

    def test_wake_respects_refresh_backoff(self):
        log = self.simulate(16, '''
screen() { if [ "$TICK" -lt 3 ]; then echo 4; else echo 2; fi; }
write_result() { [ "$1" != peak_refresh_rate ] || [ "$TICK" -ge 15 ]; }
''')
        self.assertEqual([t for t, _ in harness.events(log, harness.SF)], [0, 3, 7, 15])
        self.assertEqual([t for t, _ in harness.events(log, 'user')], [0, 3, 7, 15])
        self.assertEqual(harness.events(log, harness.BROADCAST), [(0, '3'), (6, '3'), (12, '3')])

    def test_pins_and_syntax(self):
        self.assertEqual(idle.PATH, 'system/bin/marble_refresh_sync.sh')
        self.assertEqual(sha256(self.source).hexdigest(), idle.SOURCE)
        self.assertEqual(sha256(self.script).hexdigest(), idle.TARGET)
        subprocess.run(['bash', '--posix', '-n'], input=self.script, check=True)
        for bad in (self.source + b' ', self.script):
            with self.assertRaises(ValueError):
                idle.patch(bad)
        with patch.object(idle, 'TARGET', '0' * 64), self.assertRaises(ValueError):
            idle.patch(self.source)
