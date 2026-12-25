"""基于 r53 脚本回放写入静默失败、刷新率助手重写和前台用户切换。"""
from hashlib import sha256
import subprocess
from unittest import TestCase
from unittest.mock import patch

import marble_refresh_verify as verify
import test_marble_sync as harness
from stage_r50_system import WORK, read
from test_marble_sync_state import STUB

# 记录真正生效的值。未写入时模拟系统返回 null，同时命令仍正常退出。
SETTINGS = r'''
current_user() { echo 0; }
save_rate() { return 0; }
read_rate() { echo "$2"; }
settings() {
    [ "$1" = --user ] || return 2
    local user=$2
    shift 2
    log "$user $@"
    case "$1/$2" in
        get/secure) freq "$user" ;;
        put/system)
            if save_rate "$3"; then
                case "$3" in
                    min_refresh_rate) written_min=$4 ;;
                    peak_refresh_rate) written_peak=$4 ;;
                    *) return 2 ;;
                esac
            fi
            return 0 ;;
        get/system)
            case "$3" in
                min_refresh_rate) read_rate "$3" "${written_min:-null}" ;;
                peak_refresh_rate) read_rate "$3" "${written_peak:-null}" ;;
                *) return 2 ;;
            esac ;;
        *) return 2 ;;
    esac
}
'''


class RefreshVerifyTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = read(WORK / 'r53-stability-trial/system.img', verify.PATH)
        cls.script = verify.patch(cls.original)

    def simulate(self, ticks, extra='', old=False):
        with patch.object(harness, 'SCRIPT', self.original if old else self.script):
            return harness.run(ticks, STUB + SETTINGS + extra)

    def test_silent_drop_of_either_setting(self):
        for key in ('min_refresh_rate', 'peak_refresh_rate'):
            stub = f'save_rate() {{ [ "$1" != {key} ] || [ "$TICK" -ge 6 ]; }}'
            self.assertEqual(harness.events(self.simulate(10, stub, True), harness.SF), [(0, '0')])
            new = self.simulate(10, stub)
            self.assertEqual(harness.events(new, harness.SF), [(0, '0'), (2, '0'), (6, '0')])
            self.assertEqual(harness.events(new, harness.BROADCAST), [(0, '3'), (6, '3')])
            for name in ('min_refresh_rate', 'peak_refresh_rate'):
                self.assertEqual([t for t, _ in harness.events(new, f'0 get system {name}')], [0, 2, 6])

    def test_malformed_or_inconsistent_bounds(self):
        for output in ('echo 90', 'echo Infinity', 'echo', 'echo null', 'echo 60.0; return 1',
                       'echo 60.21', 'echo 60.0.0', r"printf '60\n60\n'", 'echo 59.79',
                       'if [ "$1" = min_refresh_rate ]; then echo 60.01; else echo 59.99; fi'):
            with self.subTest(output=output):
                log = self.simulate(15, 'read_rate() { ' + output + '; }')
                self.assertEqual([t for t, _ in harness.events(log, harness.SF)], [0, 2, 6, 14])

    def test_compatible_panel_rates(self):
        for mode, low, high in [(0, '59.94', '59.94'), (1, '119.88', '119.88'),
                                (2, '60', '119.99'), (3, '90.02', '90.02')]:
            with self.subTest(mode=mode):
                log = self.simulate(12, f'''
freq() {{ echo {mode}; }}
read_rate() {{
    if [ "$1" = min_refresh_rate ]; then echo {low}; else printf '{high}\\r\\n'; fi
}}
''')
                self.assertEqual(len(harness.events(log, harness.SF)), 1)
                self.assertEqual(len(harness.events(log, '0 get system')), 2)
                self.assertEqual(len(harness.events(log, 'user')), 13)

    def test_updated_target_during_backoff(self):
        log = self.simulate(5, '''
save_rate() { [ "$TICK" -ne 0 ]; }
current_user() { if [ "$TICK" -lt 2 ]; then echo 0; else echo 10; fi; }
freq() { if [ "$1" = 0 ]; then echo 0; else echo 3; fi; }
''')
        self.assertEqual(harness.events(log, harness.SF), [(0, '0'), (2, '2')])
        self.assertEqual(harness.events(log, '10 put system peak_refresh_rate '), [(2, '90.0')])
        self.assertEqual(harness.events(log, '10 get system'), [(2, 'min_refresh_rate'), (2, 'peak_refresh_rate')])

    def test_switch_between_read_and_hardware(self):
        stub = '''
current_user() { if [ -z "$CUR_FREQ" ]; then echo 0; else echo 10; fi; }
freq() { if [ "$1" = 0 ]; then echo 0; else echo 1; fi; }
'''
        self.assertEqual(harness.events(self.simulate(5, stub, True), harness.SF), [(0, '0'), (1, '1')])
        new = self.simulate(5, stub)
        self.assertEqual(harness.events(new, harness.SF), [(2, '1')])
        self.assertFalse(harness.events(new, '0 put system'))

    def test_transient_null_and_genuine_default(self):
        stub = '''
freq() { if [ "$TICK" = 1 ] && [ "$CUR_FREQ" != null ]; then echo null; else echo 0; fi; }
'''
        self.assertEqual(harness.events(self.simulate(5, stub, True), harness.SF), [(0, '0'), (1, '1'), (2, '0')])
        self.assertEqual(harness.events(self.simulate(5, stub), harness.SF), [(0, '0')])
        unset = self.simulate(8, 'freq() { echo null; }')
        self.assertEqual(harness.events(unset, harness.SF), [(0, '1')])
        self.assertEqual(len(harness.events(unset, '0 get secure')), 9)

    def test_normal_and_doze_cost(self):
        log = self.simulate(65, 'screen() { echo 4; }')
        self.assertEqual([t for t, _ in harness.events(log, 'user')], [0, 0, 30, 60])
        self.assertEqual([t for t, _ in harness.events(log, '0 get system')], [0, 0])
        self.assertEqual([t for t, _ in harness.events(log, 'battery')], list(range(0, 65, 2)))

    def test_inputs_and_scope(self):
        subprocess.run(['bash', '--posix', '-n'], check=True, input=self.script)
        self.assertEqual(sha256(self.script).hexdigest(), verify.TARGET)
        self.assertEqual(self.original.split(b'sync_charge()')[1], self.script.split(b'sync_charge()')[1])
        for bad in (self.original[:-1], self.script):
            with self.assertRaises(ValueError): verify.patch(bad)
        with patch.object(verify, 'TARGET', '0'*64), self.assertRaises(ValueError): verify.patch(self.original)
