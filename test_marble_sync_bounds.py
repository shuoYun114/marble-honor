"""从 r55 镜像提取双服务脚本，用模拟时钟和 Android 命令回放两个入口。"""
from hashlib import sha256
import subprocess
from unittest import TestCase
from unittest.mock import patch

import marble_sync_bounds as bounds
import marble_sync_workers as workers
import test_marble_sync as harness
from stage_r50_system import WORK, read
from test_marble_sync_workers import PRELUDE


IMAGE = WORK / 'r55-recovery-trial/system.img'
# 原桩的 save_rate 可模拟静默失败，另加一处显式命令失败。
STUBS = PRELUDE.replace('put/system)', 'put/system)\n            write_result "$3" || return 1')


def writes(log):
    return [line for line in log if ' put system ' in line]


class SyncBoundsTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = read(IMAGE, workers.PATH)
        cls.script = bounds.patch(cls.original)

    def replay(self, ticks, stub, charge=False):
        script = (STUBS + stub + f'\nSTOP={ticks}\n').encode() + self.script
        command = ['bash', '--posix', '-s', '--'] + (['charge'] if charge else [])
        result = subprocess.run(command, input=script, capture_output=True, check=True,
                                timeout=5, env={'PATH': '/usr/bin:/bin'})
        return result.stderr.decode().splitlines()

    def test_raise_and_lower_with_one_silent_write_failure(self):
        # 首次切档时丢弃其中一项，settings 仍返回 0。检查每次成功落盘后的区间。
        for mode, old, new, first, second in [(1, 60, 120, 'peak', 'min'), (0, 120, 60, 'min', 'peak')]:
            for lost in (first, second):
                with self.subTest(mode=mode, lost=lost):
                    log = self.replay(6, f'''
written_min={old}.0
written_peak={old}.0
freq() {{ if [ "$TICK" = 0 ]; then echo {1 - mode}; else echo {mode}; fi; }}
save_rate() {{ [ "$TICK" != 1 ] || [ "$1" != {lost}_refresh_rate ]; }}
''')
                    saved = {'min_refresh_rate': old, 'peak_refresh_rate': old}
                    for line in writes(log):
                        tick, _, _, _, key, value = line.split()
                        if tick != '1' or key != f'{lost}_refresh_rate':
                            saved[key] = float(value)
                            self.assertLessEqual(saved['min_refresh_rate'], saved['peak_refresh_rate'], line)
                    self.assertEqual(writes(log), [
                        f'1 0 put system {first}_refresh_rate {new}.0',
                        f'{3 if lost == first else 1} 0 put system {lost}_refresh_rate {new}.0',
                        f'3 0 put system {second}_refresh_rate {new}.0',
                    ])
                    self.assertEqual(harness.events(log, harness.SF),
                                     [(0, str(1 - mode)), (1, str(mode)), (3, str(mode))])

    def test_null_bounds_during_switch_then_doze(self):
        # 第 1 秒仍能落盘，但读不出一端或两端。第 2 秒起息屏，直到第 30 秒才可重试。
        for mode, old, target in [(0, 120.0, 60.0), (1, 59.94, 120.0)]:
            for missing in ('*', 'min_refresh_rate', 'peak_refresh_rate'):
                with self.subTest(mode=mode, missing=missing):
                    log = self.replay(32, f'''
written_min={old}
written_peak={old}
freq() {{ if [ "$TICK" = 0 ]; then echo {1 - mode}; else echo {mode}; fi; }}
screen() {{ if [ "$TICK" -lt 2 ]; then echo 2; else echo 1; fi; }}
read_rate() {{
    case "$TICK/$1" in 1/{missing}) echo null ;; *) echo "$2" ;; esac
}}
''')
                    saved = dict(min_refresh_rate=old, peak_refresh_rate=old)
                    for line in writes(log):
                        tick, _, _, _, key, value = line.split()
                        self.assertIn(tick, ('1', '30'))
                        saved[key] = float(value)
                        self.assertLessEqual(saved['min_refresh_rate'], saved['peak_refresh_rate'], line)
                    self.assertEqual(list(saved.values()), [target, target])
                    self.assertEqual(harness.events(log, harness.SF),
                                     [(0, str(1 - mode)), (1, str(mode)), (30, str(mode))])

    def test_null_readback_cannot_confirm_a_dropped_write(self):
        for mode, old, first in [(0, 119.88, 'min'), (1, 59.94, 'peak')]:
            with self.subTest(mode=mode):
                log = self.replay(5, f'''
written_min={old}
written_peak={old}
freq() {{ echo {mode}; }}
save_rate() {{ if [ "$TICK" = 0 ] && [ "$1" = {first}_refresh_rate ]; then dropped=1; return 1; fi; }}
read_rate() {{ if [ "$TICK" = 0 ] && [ "$dropped" = 1 ]; then echo null; else echo "$2"; fi; }}
''')
                self.assertEqual([line.split()[4] for line in writes(log) if line.startswith('0 ')],
                                 [f'{first}_refresh_rate'])
                self.assertEqual(harness.events(log, harness.SF), [(0, str(mode)), (2, str(mode))])
                self.assertEqual(len(writes(log)), 3)

    def test_unset_bounds_initialize_and_keep_calibration(self):
        # 未设置时，直到各自成功写入前，同一项连续读取始终返回 null。
        log = self.replay(8, 'freq() { echo 3; }')
        self.assertEqual(harness.events(log, harness.SF), [(0, '2')])
        self.assertEqual(writes(log), ['0 0 put system min_refresh_rate 0.0',
                                       '0 0 put system peak_refresh_rate 90.0',
                                       '0 0 put system min_refresh_rate 90.0'])
        for mode, known, missing, calibrated in [(0, 'peak', 'min', '59.94'), (1, 'min', 'peak', '119.88')]:
            with self.subTest(mode=mode):
                log = self.replay(5, f'written_{known}={calibrated}\nfreq() {{ echo {mode}; }}')
                self.assertEqual(writes(log), [f'0 0 put system {missing}_refresh_rate {calibrated}'])

    def test_failed_write_resumes_from_last_confirmed_bound(self):
        for mode, old, key, target in [(1, 60, 'min', 120), (0, 120, 'peak', 60)]:
            with self.subTest(mode=mode):
                log = self.replay(5, f'''
written_min={old}.0
written_peak={old}.0
freq() {{ echo {mode}; }}
write_result() {{ [ "$TICK" != 0 ] || [ "$1" != {key}_refresh_rate ]; }}
''')
                self.assertEqual(writes(log)[1:], [f'{t} 0 put system {key}_refresh_rate {target}.0' for t in (0, 2)])

    def test_partial_change_then_revert(self):
        log = self.replay(5, '''
written_min=59.94
written_peak=59.94
freq() { if [ "$TICK" = 1 ]; then echo 1; else echo 0; fi; }
save_rate() { [ "$1" != min_refresh_rate ] || [ "$TICK" != 1 ]; }
''')
        self.assertEqual(writes(log), ['1 0 put system peak_refresh_rate 120.0',
                                       '1 0 put system min_refresh_rate 120.0',
                                       '3 0 put system peak_refresh_rate 59.94'])
        self.assertEqual(harness.events(log, harness.SF), [(0, '0'), (1, '1'), (3, '0')])

    def test_doze_polling_wake_modes_and_calibration(self):
        log = self.replay(64, '''
written_min=59.94
written_peak=119.88
screen() { if [ "$TICK" -lt 61 ]; then echo 3; else echo 2; fi; }
freq() { case "$TICK" in 0) echo 2 ;; 30) echo 1 ;; 60) echo 0 ;; *) echo 3 ;; esac; }
''')
        self.assertEqual([t for t, _ in harness.events(log, '0 get secure')], [0, 30, 60, 61, 62, 63])
        self.assertEqual(harness.events(log, harness.SF), [(0, '1'), (30, '1'), (60, '0'), (61, '2')])
        self.assertEqual(writes(log), ['30 0 put system min_refresh_rate 119.88',
                                       '60 0 put system min_refresh_rate 60.0',
                                       '60 0 put system peak_refresh_rate 60.0',
                                       '61 0 put system peak_refresh_rate 90.0',
                                       '61 0 put system min_refresh_rate 90.0'])
        self.assertFalse(any(t > 61 for t, _ in harness.events(log, '0 get system')))
        self.assertFalse(harness.events(log, 'battery') or harness.events(log, harness.BROADCAST))

    def test_legacy_infinity_is_replaced_and_read_back(self):
        log = self.replay(6, 'written_min=Infinity\nwritten_peak=Infinity')
        self.assertEqual(writes(log), ['0 0 put system min_refresh_rate 60.0',
                                       '0 0 put system peak_refresh_rate 60.0'])
        self.assertEqual(harness.events(log, harness.SF), [(0, '0')])
        log = self.replay(6, 'written_min=59.94\nwritten_peak=Infinity')
        self.assertEqual(writes(log), ['0 0 put system peak_refresh_rate 59.94'])

    def test_invalid_bounds_and_missing_physical_reply_back_off(self):
        for stub in ('written_min=NaN\nwritten_peak=120.0', 'read_rate() { echo 120; return 1; }', '''
service() {
    if [ "$1" = check ]; then ready; return; fi
    log "$@"
    echo 'Result: Parcel(Error)'
}
'''):
            with self.subTest(stub=stub):
                log = self.replay(17, stub)
                self.assertEqual(writes(log), [])
                self.assertEqual(harness.events(log, harness.SF), [(t, '0') for t in (0, 2, 6, 14)])

    def test_switch_between_bounds(self):
        log = self.replay(5, '''
written_min=60.0
written_peak=60.0
current_user() { if [ "$written_peak" = 60.0 ]; then echo 0; else echo 10; fi; }
freq() { if [ "$1" = 0 ]; then echo 1; else echo 3; fi; }
''')
        self.assertEqual(writes(log), ['0 0 put system peak_refresh_rate 120.0',
                                       '2 10 put system min_refresh_rate 90.0',
                                       '2 10 put system peak_refresh_rate 90.0'])
        self.assertEqual(harness.events(log, harness.SF), [(0, '1'), (2, '2')])

    def test_first_unplug_during_startup_read_backoff(self):
        log = self.replay(16, '''
plug() { if [ "$TICK" -lt 4 ]; then echo 1; else echo 0; fi; }
battery() { return 1; }
''', charge=True)
        self.assertEqual(harness.events(log, 'battery'), [(0, 'battery'), (2, 'battery')])
        self.assertEqual(harness.events(log, harness.BROADCAST), [(4, '0')])
        self.assertFalse(harness.events(log, 'user') or harness.events(log, harness.SF))

    def test_failed_clear_respects_backoff_until_receipt(self):
        for unplug, expected in [(0, [0, 2, 6, 14, 22]), (4, [4, 12, 20])]:
            with self.subTest(unplug=unplug):
                log = self.replay(34, f'''
plug() {{ if [ "$TICK" -lt {unplug} ]; then echo 1; else echo 0; fi; }}
battery() {{ return 1; }}
finish_broadcast() {{
    if [ "$TICK" -lt 20 ]; then echo 'Broadcast wait for finish timeout';
    else echo 'Broadcast completed: result=0'; fi
}}
''', charge=True)
                self.assertEqual(harness.events(log, harness.BROADCAST), [(t, '0') for t in expected])

    def test_replug_during_failed_clear_backoff(self):
        for connected in (1, 2):
            with self.subTest(connected=connected):
                log = self.replay(16, f'''
plug() {{ case "$TICK" in 0|2) echo 1 ;; 6|8|10) echo {connected} ;; *) echo 0 ;; esac; }}
battery() {{ [ "$TICK" -ge 6 ] || return 1; powered 3300000; }}
finish_broadcast() {{
    if [ "$TICK" = 4 ]; then echo 'Broadcast wait for finish timeout';
    else echo 'Broadcast completed: result=0'; fi
}}
''', charge=True)
                self.assertEqual(harness.events(log, harness.BROADCAST), [(4, '0'), (6, '3'), (12, '0')])
                self.assertEqual([t for t, _ in harness.events(log, 'battery')], [0, 2, 6, 8, 10])

    def test_replug_wakes_once_then_failures_back_off(self):
        log = self.replay(26, '''
plug() { case "$TICK" in 4) echo 0 ;; 6) return 1 ;; 8) echo 2 ;; *) echo 1 ;; esac; }
battery() { return 1; }
finish_broadcast() { echo 'Broadcast wait for finish timeout'; }
''', charge=True)
        self.assertEqual([t for t, _ in harness.events(log, 'battery')], [0, 2, 8, 16, 24])
        self.assertEqual(harness.events(log, harness.BROADCAST), [(4, '0')])

    def test_scope_and_pins(self):
        self.assertEqual(bounds.PATH, workers.PATH)
        self.assertEqual(bounds.SOURCE, workers.TARGET)
        self.assertEqual(sha256(self.original).hexdigest(), bounds.SOURCE)
        self.assertEqual(sha256(self.script).hexdigest(), bounds.TARGET)
        self.assertEqual(sha256(read(IMAGE, workers.RC)).hexdigest(), workers.RC_TARGET)
        # 充电只增加插拔状态和重接判断，首次初始化、物理模式与回执、刷新轮询均保留原文。
        prefix = self.original.split(b'# SettingsProvider')[0]
        prefix = prefix.replace(b'CHARGE_ATTEMPT=0', b'CHARGE_ATTEMPT=""\nLAST_PLUG=""')
        due = b'    if [ "$TICK" -ge "$CHARGE_NEXT" ] ||\n'
        replug = b'''    PLUG=${PLUG%"$CR"}
    case "$LAST_PLUG/$PLUG" in 0/1|0/2) CHARGE_NEXT=0 ;; esac
    case "$PLUG" in 0|1|2) LAST_PLUG=$PLUG ;; esac
'''
        self.assertTrue(self.script.startswith(prefix.replace(due, replug + due)))
        start = self.original.index(b'sync_refresh() {')
        end = self.original.index(b'    settings --user "$FREQ_USER" put system', start)
        self.assertIn(self.original[start:end], self.script)
        self.assertTrue(self.script.endswith(self.original[self.original.index(b'    LAST_FREQ=$FREQ_USER/'):]))
        for bad in (self.original[:-1], self.original + b' ', self.script):
            with self.assertRaises(ValueError):
                bounds.patch(bad)
        with patch.object(bounds, 'TARGET', '0' * 64), self.assertRaises(ValueError):
            bounds.patch(self.original)
        for shell in (['bash', '--posix'], ['/bin/sh']):
            subprocess.run([*shell, '-n'], input=self.script, check=True)
