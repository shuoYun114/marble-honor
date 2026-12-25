"""只读提取 r54 的实际同步脚本，回放系统设置、前台用户和充电命令。"""
from hashlib import sha256
import subprocess
from unittest import TestCase
from unittest.mock import patch

import marble_charge_reply as charge
import marble_refresh_policy as policy
import test_marble_sync as harness
from stage_r50_system import WORK, read
from test_marble_charge_reply import BROADCAST
from test_marble_refresh_verify import SETTINGS, STUB


def writes(log):
    return [line for line in log if ' put system ' in line]


class RefreshPolicyTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = read(WORK / 'r54-display-trial/system.img', policy.PATH)
        cls.script = policy.patch(cls.original)

    def simulate(self, ticks, extra=''):
        with patch.object(harness, 'SCRIPT', self.script):
            return harness.run(ticks, STUB + SETTINGS + BROADCAST + extra)

    def test_four_modes_without_debug_override(self):
        log = self.simulate(6, '''
freq() { case "$TICK" in 0|1|2|3) echo "$TICK" ;; *) echo 2 ;; esac; }
''')
        self.assertEqual(harness.events(log, 'call '), [])
        self.assertEqual(writes(log), [
            '0 0 put system peak_refresh_rate 60.0', '0 0 put system min_refresh_rate 60.0',
            '1 0 put system peak_refresh_rate 120.0', '1 0 put system min_refresh_rate 120.0',
            '2 0 put system min_refresh_rate 60.0',
            '3 0 put system min_refresh_rate 90.0', '3 0 put system peak_refresh_rate 90.0',
            '4 0 put system min_refresh_rate 60.0', '4 0 put system peak_refresh_rate 120.0',
        ])

    def test_all_panel_transitions_keep_each_intermediate_range_ordered(self):
        modes = {0: (59.94, 59.94), 1: (119.88, 119.88), 2: (59.94, 119.88), 3: (90.02, 90.02)}
        for old, (low, high) in modes.items():
            for new, target in modes.items():
                with self.subTest(old=old, new=new):
                    log = self.simulate(4, f'written_min={low}\nwritten_peak={high}\nfreq() {{ echo {new}; }}')
                    bounds = {'min_refresh_rate': low, 'peak_refresh_rate': high}
                    for line in writes(log):
                        tick, user, _, _, key, value = line.split()
                        self.assertEqual((tick, user), ('0', '0'))
                        bounds[key] = float(value)
                        self.assertLessEqual(bounds['min_refresh_rate'], bounds['peak_refresh_rate'])
                    for rate, expected in zip(bounds.values(), target):
                        self.assertAlmostEqual(rate, expected, delta=0.2)

    def test_confirm_first_write_before_crossing_old_bound(self):
        for mode, old, new, first, second in [(1, 60, 120, 'peak', 'min'), (0, 120, 60, 'min', 'peak')]:
            with self.subTest(mode=mode):
                log = self.simulate(16, f'''
written_min={old}.0
written_peak={old}.0
freq() {{ echo {mode}; }}
save_rate() {{ [ "$1" != {first}_refresh_rate ] || [ "$TICK" -ge 14 ]; }}
''')
                self.assertEqual(writes(log), [
                    f'{t} 0 put system {first}_refresh_rate {new}.0' for t in (0, 2, 6, 14)
                ] + [f'14 0 put system {second}_refresh_rate {new}.0'])
                self.assertEqual(harness.events(log, harness.BROADCAST), [(0, '3'), (6, '3'), (12, '3')])

    def test_apk_calibration_is_preserved(self):
        for mode, low, high in [(0, '59.94', '59.94'), (1, '119.88', '119.88'),
                                (2, '59.94', '119.88'), (3, '90.02', '90.02')]:
            with self.subTest(mode=mode):
                log = self.simulate(12, f'''
written_min={low}
written_peak={high}
freq() {{ echo {mode}; }}
read_rate() {{ printf '%s\\r\\n' "$2"; }}
''')
                self.assertEqual(writes(log), [])
                self.assertEqual(len(harness.events(log, '0 get system')), 2)
                self.assertEqual(len(harness.events(log, '0 get secure')), 12)
                self.assertEqual(len(harness.events(log, 'user')), 13)

    def test_preserve_calibrated_endpoint_when_narrowing_or_widening(self):
        log = self.simulate(5, '''
written_min=59.94
written_peak=119.88
freq() { if [ "$TICK" = 0 ]; then echo 1; else echo 2; fi; }
''')
        self.assertEqual(writes(log), ['0 0 put system min_refresh_rate 119.88',
                                       '1 0 put system min_refresh_rate 60.0'])

    def test_transient_null_does_not_erase_panel_values(self):
        log = self.simulate(4, '''
written_min=59.94
written_peak=119.88
freq() { echo 2; }
read_rate() {
    if [ "$1" = peak_refresh_rate ] && [ -z "$SAVED_PEAK" ]; then echo null; else echo "$2"; fi
}
''')
        self.assertEqual(writes(log), [])

    def test_missing_peak_when_lowering_and_missing_min_when_raising(self):
        for low, high, mode, first in [('119.88', 'null', 0, 'min'), ('null', '59.94', 1, 'peak')]:
            with self.subTest(mode=mode):
                log = self.simulate(4, f'written_min={low}\nwritten_peak={high}\nfreq() {{ echo {mode}; }}')
                self.assertEqual(len(writes(log)), 2)
                self.assertIn(f'{first}_refresh_rate', writes(log)[0])

    def test_second_write_dropped_then_target_changes(self):
        log = self.simulate(5, '''
written_min=60.0
written_peak=60.0
freq() { if [ "$TICK" = 1 ]; then echo 1; else echo 0; fi; }
save_rate() { [ "$1" != min_refresh_rate ] || [ "$TICK" != 1 ]; }
''')
        self.assertEqual(writes(log), ['1 0 put system peak_refresh_rate 120.0',
                                       '1 0 put system min_refresh_rate 120.0',
                                       '3 0 put system peak_refresh_rate 60.0'])

    def test_malformed_or_failed_reads_back_off(self):
        for error in ('echo Infinity', 'echo', 'echo 60.0; return 1', 'echo 60.0.0', r"printf '60\n60\n'"):
            with self.subTest(error=error):
                log = self.simulate(16, 'read_rate() { ' + error + '; }')
                self.assertEqual(writes(log), [])
                self.assertEqual([t for t, _ in harness.events(log, '0 get secure')], [0, 2, 6, 14])

    def test_switch_during_read_retries_current_user(self):
        log = self.simulate(5, '''
current_user() { if [ -z "$CUR_FREQ" ]; then echo 0; else echo 10; fi; }
freq() { if [ "$1" = 0 ]; then echo 0; else echo 3; fi; }
''')
        self.assertEqual(writes(log), ['2 10 put system peak_refresh_rate 90.0',
                                       '2 10 put system min_refresh_rate 90.0'])
        self.assertEqual(writes(self.simulate(5, 'current_user() { echo -1; }')), [])

    def test_default_smart_when_unset(self):
        log = self.simulate(7, 'freq() { echo null; }\ndefault_freq() { echo; }')
        self.assertEqual(writes(log), ['0 0 put system peak_refresh_rate 120.0',
                                       '0 0 put system min_refresh_rate 60.0'])
        self.assertEqual(len(harness.events(log, '0 get secure')), 8)

    def test_idle_and_charge_cost(self):
        for state in (1, 3, 4):
            with self.subTest(state=state):
                log = self.simulate(65, f'written_min=60.0\nwritten_peak=60.0\nscreen() {{ echo {state}; }}')
                self.assertEqual([t for t, _ in harness.events(log, 'user')], [0, 0, 30, 60])
                self.assertEqual([t for t, _ in harness.events(log, '0 get system')], [0, 0])
                self.assertEqual([t for t, _ in harness.events(log, 'battery')], list(range(0, 65, 2)))
                self.assertEqual([t for t, _ in harness.events(log, harness.BROADCAST)], list(range(0, 65, 6)))

    def test_pins_scope_and_syntax(self):
        self.assertEqual(policy.PATH, 'system/bin/marble_refresh_sync.sh')
        self.assertEqual(policy.SOURCE, charge.TARGET)
        self.assertEqual(sha256(self.original).hexdigest(), policy.SOURCE)
        self.assertEqual(sha256(self.script).hexdigest(), policy.TARGET)
        subprocess.run(['bash', '--posix', '-n'], check=True, input=self.script)
        self.assertNotIn(b'1035', self.script)
        self.assertNotIn(b'service call', self.script)
        self.assertEqual(self.original.split(b'charge_broadcast()')[1], self.script.split(b'charge_broadcast()')[1])
        for bad in (self.original[:-1], self.script):
            with self.assertRaises(ValueError):
                policy.patch(bad)
        with patch.object(policy, 'TARGET', '0' * 64), self.assertRaises(ValueError):
            policy.patch(self.original)
