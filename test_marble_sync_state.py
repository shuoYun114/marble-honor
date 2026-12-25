"""用 r52 脚本对照前台用户切换及充电广播失败后的拔线时序。"""
import subprocess
from unittest import TestCase
from unittest.mock import patch

import marble_sync_state as state
import test_marble_sync as harness
from stage_r50_system import WORK, read

STUB = r'''
current_user() { if [ "$TICK" -lt 2 ]; then echo 0; else printf '10\r\n'; fi; }
cmd() { [ "$*" = 'activity get-current-user' ] || return 2; log user; current_user; }
service() {
    if [ "$1" = check ]; then ready; return; fi
    log "$@"
    echo 'Result: Parcel(NULL)'
}
settings() {
    local user=auto
    if [ "$1" = --user ]; then user=$2; shift 2; fi
    log "$user $@"
    if [ "$1" = get ]; then freq "$user"; return; fi
    write_result "$3"
}
'''


class StateTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = read(WORK / 'r52-daily-trial/system.img', state.PATH)
        cls.new = state.patch(cls.old)

    def simulate(self, ticks, extra='', old=False):
        with patch.object(harness, 'SCRIPT', self.old if old else self.new):
            return harness.run(ticks, STUB + extra)

    def test_same_frequency_distinct_users(self):
        old = self.simulate(6, old=True)
        self.assertEqual(harness.events(old, harness.SF), [(0, '0')])
        new = self.simulate(6)
        self.assertEqual(harness.events(new, harness.SF), [(0, '0'), (2, '0')])
        for tick, user in ((0, 0), (2, 10)):
            for key in ('min', 'peak'):
                self.assertIn(f'{tick} {user} put system {key}_refresh_rate 60.0', new)
        self.assertFalse(any('auto' in line for line in new))

    def test_invalid_user_no_write(self):
        for error in ('echo -10000', 'echo 10; return 1', 'echo', 'echo all', 'echo "Current user not set"'):
            with self.subTest(error=error):
                log = self.simulate(8, 'current_user() { ' + error + '; }')
                self.assertEqual(harness.events(log, 'user'), [(0, 'user'), (2, 'user'), (6, 'user')])
                self.assertFalse(any('settings' in line or ' put ' in line or ' get ' in line for line in log))
                self.assertFalse(harness.events(log, harness.SF))
                self.assertEqual(harness.events(log, harness.BROADCAST), [(0, '3'), (6, '3')])

    def test_switch_during_retry(self):
        log = self.simulate(5, '''
freq() { if [ "$1" = 10 ]; then echo 3; else echo 0; fi; }
write_result() { [ "$1" != peak_refresh_rate ] || [ "$TICK" != 0 ]; }
''')
        self.assertEqual(harness.events(log, harness.SF), [(0, '0'), (2, '2')])
        self.assertIn('2 10 put system peak_refresh_rate 90.0', log)
        self.assertIn('2 10 put system min_refresh_rate 90.0', log)

    def test_screen_off(self):
        log = self.simulate(33, 'screen() { if [ "$TICK" -lt 31 ]; then echo 1; else echo 2; fi; }')
        self.assertEqual([t for t, _ in harness.events(log, 'user')], [0, 30, 31, 32])

    def test_disconnect_after_failed_keepalive(self):
        extra = '''
plug() { if [ "$TICK" -ge 10 ]; then echo 0; else echo 1; fi; }
write_result() { [ "$1" != am ] || [ "$TICK" -lt 6 ] || [ "$TICK" -ge 15 ]; }
'''
        self.assertEqual(harness.events(self.simulate(20, extra, old=True), harness.BROADCAST),
                         [(0, '3'), (6, '3'), (8, '3'), (12, '0')])
        self.assertEqual(harness.events(self.simulate(20, extra), harness.BROADCAST),
                         [(0, '3'), (6, '3'), (8, '3'), (10, '0'), (18, '0')])

    def test_error_parcel_and_recovery(self):
        log = self.simulate(9, '''
service() {
    if [ "$1" = check ]; then ready; return; fi
    log "$@"
    if [ "$TICK" -lt 6 ]; then echo 'Result: Parcel(Error: 0xffffffffffffffea "Invalid argument")';
    else echo 'Result: Parcel(NULL)'; fi
}
''')
        self.assertEqual(harness.events(log, harness.SF), [(0, '0'), (2, '0'), (6, '0')])
        self.assertEqual(harness.events(log, '10 put system peak_refresh_rate'), [(6, '60.0')])

    def test_scope(self):
        subprocess.run(['bash', '-n'], input=self.new, check=True)
        for bad in (self.old[:-1], self.new):
            with self.assertRaises(ValueError): state.patch(bad)
