"""在主机上运行同步脚本，用模拟的 Android 命令记录实际调用。"""

import subprocess
import unittest

from r46_power import patch_refresh_sync
from stage_r43_system import REFRESH_SYNC_SCRIPT_R43
from stage_r45_system import patch_refresh_sync_r45


R45 = patch_refresh_sync_r45(REFRESH_SYNC_SCRIPT_R43)
STUBS = r'''
exec 3>&2
service() { echo found; echo "$*" >&3; }
getprop() {
    case "$1" in
        debug.tracing.plug_type) printf '%s\n' "$PLUG" ;;
        *) echo 1 ;;
    esac
}
settings() { if [ "$1" = get ]; then printf '1\r\n'; else echo "$*" >&3; fi; }
dumpsys() {
    echo "$*" >&3
    [ "$PLUG" = 0 ] && return
    printf 'AC powered: true\r\nstatus: 2\r\nMax charging current: 3300000\r\nMax charging voltage: 10000000\r\n'
}
am() { echo "broadcast $*" >&3; }
sleep() {
    if [ "$1" = 1 ]; then
        [ "$TICK" -lt 11 ] || exit 0
        if [ "$TICK" -eq 8 ]; then PLUG=0; fi
    fi
}
'''


class SyncTest(unittest.TestCase):
    def simulate(self, plug):
        script = STUBS.encode() + f'PLUG={plug}\n'.encode() + patch_refresh_sync(R45)
        log = subprocess.run(['sh'], input=script, capture_output=True, timeout=5, check=True)
        return log.stderr.decode().splitlines()

    def test_unplugged(self):
        calls = self.simulate('0')
        self.assertEqual(calls.count('battery'), 0)
        self.assertFalse(any(s.startswith('broadcast ') for s in calls))
        self.assertEqual(calls.count('put system min_refresh_rate 120.0'), 1)

    def test_charge_keepalive_and_disconnect(self):
        for plug in ('1', '2', '', 'unknown'):
            with self.subTest(plug=plug):
                calls = self.simulate(plug)
                self.assertEqual([s.split()[-1] for s in calls if s.startswith('broadcast ')],
                                 ['3', '3', '0'])
                self.assertEqual(calls.count('battery'), 4)
                self.assertEqual(calls.count('call SurfaceFlinger 1035 i32 1'), 1)


class ScreenStateTest(unittest.TestCase):
    def simulate(self, screen):
        # 第 2 轮切换刷新率；第 8 轮模拟拔线，亮屏时应立即重读。
        stubs = r'''
getprop() {
    case "$1" in
        debug.tracing.screen_state) printf '%s\n' "$SCREEN" ;;
        debug.tracing.plug_type) printf '%s\n' "$PLUG" ;;
        *) echo 1 ;;
    esac
}
settings() {
    if [ "$1" = get ]; then
        echo "read $TICK" >&3
        if [ "$TICK" -lt 2 ]; then echo 1; else echo 0; fi
    else
        echo "$*" >&3
    fi
}
sleep() {
    if [ "$1" = 1 ]; then
        [ "$TICK" -lt 33 ] || exit 0
        if [ "$TICK" -eq 8 ]; then PLUG=0; fi
        if [ "$TICK" -eq 31 ]; then SCREEN=2; fi
    fi
}
'''
        header = STUBS + stubs + f'PLUG=1\nSCREEN={screen}\n'
        result = subprocess.run(['sh'], input=header.encode() + patch_refresh_sync(R45),
                                capture_output=True, timeout=5, check=True)
        return result.stderr.decode().splitlines()

    def test_off_screen_does_not_poll_settings(self):
        calls = self.simulate('1')
        self.assertEqual([c for c in calls if c.startswith('read ')],
                         ['read 0', 'read 30', 'read 31', 'read 32'])
        self.assertEqual(calls.count('put system min_refresh_rate 60.0'), 1)
        self.assertEqual([c.split()[-1] for c in calls if c.startswith('broadcast ')], ['3', '3', '0'])

    def test_on_doze_or_unknown_preserves_polling(self):
        for screen in ('2', '3', '', 'bad'):
            with self.subTest(screen=screen):
                calls = self.simulate(screen)
                self.assertEqual(sum(c.startswith('read ') for c in calls), 33)
