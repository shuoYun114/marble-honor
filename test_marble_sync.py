"""只读提取基线，用 Bash 函数模拟 Android 命令和时钟。"""

from hashlib import sha256
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch as mock_patch


ROOT = Path(__file__).resolve().parent
SCRIPT = (ROOT / 'marble_refresh_sync.sh').read_bytes()
IMAGE = ROOT / 'work/dsu/r51-card-trial/system.img'


def baseline():
    return subprocess.check_output([
        'dump.erofs', '--cat', '--path=/system/bin/marble_refresh_sync.sh', IMAGE,
    ])


class PatchTest(unittest.TestCase):
    def test_pins(self):
        import marble_sync as sync
        source = baseline()
        self.assertEqual(sync.PATH, 'system/bin/marble_refresh_sync.sh')
        self.assertEqual(sync.SOURCE, 'b87cb91534b60a0a48073068fe6dc91711e4744916e994e442ba3f1fc36c90cb')
        self.assertEqual(sha256(source).hexdigest(), sync.SOURCE)
        self.assertEqual(sync.patch(source), SCRIPT)
        self.assertEqual(sha256(SCRIPT).hexdigest(), sync.TARGET)
        for bad in (source + b' ', SCRIPT):
            with self.assertRaises(ValueError):
                sync.patch(bad)
        with mock_patch.object(Path, 'read_bytes', return_value=SCRIPT + b' '):
            with self.assertRaises(ValueError):
                sync.patch(source)


STUBS = r'''
exec 3>&2
START=0
log() { printf '%s %s\n' "$TICK" "$*" >&3; }
sleep() {
    if [ "$1" = 1 ]; then
        if [ "$TICK" = 0 ]; then
            START=$((START + 1))
            [ "$START" -le 8 ] || exit 90
        elif [ "$TICK" -ge "$STOP" ]; then
            exit 0
        fi
    fi
}
ready() { echo 'Service SurfaceFlinger: found'; }
service() {
    if [ "$1" = check ]; then log "check $START"; ready; return; fi
    log "$@"
    write_result sf
}
write_result() { return 0; }
getprop() {
    case "$1" in
        debug.tracing.screen_state) screen ;;
        debug.tracing.plug_type) plug ;;
        msc.agp.screen_default_freq) log default; default_freq ;;
        *) echo 1 ;;
    esac
}
screen() { echo 2; }
plug() { echo 1; }
default_freq() { echo 1; }
settings() {
    if [ "$1" = get ]; then log "$@"; freq; return; fi
    log "$@"
    write_result "$3"
}
freq() { printf '0\r\n'; }
dumpsys() { log "$@"; battery; }
battery() { powered 3300000; }
powered() {
    printf '  AC powered: true\r\n  status: %s\r\n  Max charging current: %s\r\n  Max charging voltage: 10000000\r\n' "${2:-2}" "$1"
}
am() { log "$@"; write_result am; }
'''


def run(ticks, overrides=''):
    script = (STUBS + overrides + f'\nSTOP={ticks}\n').encode() + SCRIPT
    out = subprocess.run(['bash', '--posix'], input=script, capture_output=True,
                         timeout=5, check=True, env={'PATH': '/usr/bin:/bin'})
    return out.stderr.decode().splitlines()


def events(log, command):
    return [(int(tick), args.split()[-1]) for tick, args in (s.split(' ', 1) for s in log)
            if args.startswith(command)]


SF = 'call SurfaceFlinger 1035 i32 '
BROADCAST = ('broadcast --user all -a hihonor.intent.action.BATTERY_QUICK_CHARGE '
             '-f 0x60000000 --es quick_charge_status ')


class SyncTest(unittest.TestCase):
    def test_service_not_found(self):
        log = run(1, '''
ready() {
    case "$START" in
        0) echo 'Service SurfaceFlinger: not found' ;;
        1) echo 'Service SurfaceFlinger: found'; return 1 ;;
        *) printf 'Service SurfaceFlinger: found\\r\\n' ;;
    esac
}
''')
        self.assertEqual(log[:3], ['0 check 0', '0 check 1', '0 check 2'])
        self.assertEqual(events(log, SF), [(0, '0')])

    def test_settings_failure_never_promotes_60(self):
        for failure in ('return 1', 'echo 1; return 1', 'echo', 'echo error', 'echo 4'):
            with self.subTest(failure=failure):
                log = run(5, 'freq() { if [ "$TICK" = 0 ]; then echo 0; return; fi; '
                          + failure + '; }')
                self.assertEqual(events(log, SF), [(0, '0')])
                self.assertEqual(events(log, 'put system peak_refresh_rate '), [(0, '60.0')])

    def test_default_property_failure_then_recovery(self):
        for failure in ('return 1', 'echo 1; return 1', 'echo bad'):
            with self.subTest(failure=failure):
                log = run(5, '''
freq() { if [ "$TICK" = 0 ]; then echo 0; else echo null; fi; }
default_freq() { if [ "$TICK" -lt 3 ]; then %s; else echo 3; fi; }
''' % failure)
                self.assertEqual(events(log, SF), [(0, '0'), (3, '2')])

    def test_refresh_write_retries(self):
        for step in ('sf', 'min_refresh_rate', 'peak_refresh_rate'):
            with self.subTest(step=step):
                log = run(10, f'write_result() {{ [ "$1" != {step} ] || [ "$TICK" -ge 5 ]; }}')
                self.assertEqual(events(log, SF), [(0, '0'), (2, '0'), (6, '0')])
                self.assertIn('6 put system peak_refresh_rate 60.0', log)
                self.assertEqual(events(log, BROADCAST), [(0, '3'), (6, '3')])

    def test_partial_write_then_user_reverts(self):
        log = run(5, '''
freq() { if [ "$TICK" = 1 ]; then echo 1; else echo 0; fi; }
write_result() { [ "$1" != peak_refresh_rate ] || [ "$TICK" != 1 ]; }
''')
        self.assertEqual(events(log, SF), [(0, '0'), (1, '1'), (3, '0')])
        self.assertIn('3 put system min_refresh_rate 60.0', log)

    def test_battery_failure_keeps_last_display(self):
        for failure in ('return 1', 'echo', 'echo error', 'powered 0; return 1',
                        'echo "AC powered: true"', 'powered bad'):
            with self.subTest(failure=failure):
                log = run(7, '''battery() {
    if [ "$TICK" = 2 ]; then %s; else powered 3300000; fi
}''' % failure)
                self.assertEqual(events(log, BROADCAST), [(0, '3'), (6, '3')])

    def test_unplug_during_battery_backoff(self):
        log = run(12, '''
plug() { if [ "$TICK" -ge 6 ]; then echo 0; else echo 1; fi; }
battery() { [ "$TICK" = 0 ] || return 1; powered 3300000; }
''')
        self.assertEqual(events(log, BROADCAST), [(0, '3'), (6, '0')])
        self.assertEqual([t for t, _ in events(log, 'battery')], [0, 2, 4])

    def test_failed_disconnect_broadcast_retries(self):
        log = run(11, '''
plug() { if [ "$TICK" = 0 ]; then echo 1; else echo 0; fi; }
write_result() { [ "$1" != am ] || [ "$TICK" = 0 ] || [ "$TICK" -ge 7 ]; }
''')
        self.assertEqual(events(log, BROADCAST), [(0, '3'), (2, '0'), (4, '0'), (8, '0')])
        self.assertEqual(events(log, 'battery'), [(0, 'battery')])

    def test_persistent_read_failures_are_bounded(self):
        log = run(18, '''
freq() { return 1; }
battery() { return 1; }
''')
        for command in ('get secure hw_screen_freq', 'battery'):
            self.assertEqual([tick for tick, _ in events(log, command)], [0, 2, 6, 14])
        self.assertFalse(events(log, SF) or events(log, BROADCAST))

    def test_normal_modes_and_default(self):
        log = run(6, r'''
freq() { case "$TICK" in 0|1|2|3) printf '%s\r\n' "$TICK" ;; *) echo null ;; esac; }
default_freq() { if [ "$TICK" = 4 ]; then printf '0\r\n'; fi; }
''')
        for command, values in [(SF, '0 1 1 2 0 1'),
                                ('put system min_refresh_rate ', '60.0 120.0 60.0 90.0 60.0 60.0'),
                                ('put system peak_refresh_rate ', '60.0 120.0 120.0 90.0 60.0 120.0')]:
            self.assertEqual(events(log, command), list(enumerate(values.split())))

    def test_screen_off_and_wake(self):
        log = run(33, '''
screen() { if [ "$TICK" -lt 31 ]; then echo 1; else echo 2; fi; }
freq() { if [ "$TICK" -lt 31 ]; then echo 0; else echo 3; fi; }
plug() { echo 0; }
''')
        self.assertEqual([t for t, _ in events(log, 'get secure')], [0, 30, 31, 32])
        self.assertEqual(events(log, SF), [(0, '0'), (31, '2')])
        self.assertFalse(events(log, 'battery') or events(log, BROADCAST))

    def test_charge_thresholds_keepalive_and_unplug(self):
        log = run(15, '''
plug() { echo unknown; }
battery() {
    case "$TICK" in
        0) powered 1499999 ;;
        2) powered 1500000 5 ;;
        4) powered 2699999 ;;
        8) powered 3300000 3 ;;
        12|14) printf 'AC powered: false\\nUSB powered: false\\n' ;;
        *) powered 2700000 ;;
    esac
}
''')
        self.assertEqual(events(log, BROADCAST), [(2, '2'), (6, '3'), (8, '0'), (10, '3'), (12, '0')])
        self.assertEqual([t for t, _ in events(log, 'battery')], list(range(0, 15, 2)))


if __name__ == '__main__':
    unittest.main()
