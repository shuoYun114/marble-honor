"""用内存中的命令桩核对设备端输出和每条只读查询。"""

from pathlib import Path
from shlex import quote
import subprocess
from unittest import TestCase


SCRIPT = Path(__file__).with_name('inspect_marble_glass.sh')
MAGIC = 'getprop ro.build.version.magic'
WM = 'wm disable-blur'
UI = 'dumpsys activity service com.android.systemui/.SystemUIService'
QUERIES = {
    MAGIC: 'MagicOS_11.0',
    WM: 'Blur supported on device: true\nBlur enabled: false',
    'settings get global systemui_current_transparent_mode': '1',
    'settings --user current get system system_current_transparent_mode': '1',
    'settings --user current get system TRANSPARENCY_MAIN_SWITCH': '0',
    'settings --user current get system transparency_material': '2',
    'settings --user current get system transparency_value': '60',
    'settings --user current get system blur_force_close': '0',
    'getprop sf.hwui.viewBlurBackground': '1',
    'getprop magic_agp_window_blur_effect_enable': '0',
    'getprop init.svc.AGPService': 'running',
    UI: ('  Notification private title and text\n'
         '\t mWindowHasBlurs: false\n  mIsWindowBlur: false\n'
         '  mIsUseTwiceBlur: true\n  isSupportRealTimeBlurOnKeyguard: false\n'
         '  mIsWindowBlur: false\n  mIsWindowBlur: true private\n'
         '  private mWindowHasBlurs: true\n  other: isSupportRealTimeBlurOnKeyguard: true'),
}

# fd 3 记录调用，fd 4 截取设备端输出（含 stderr），宿主端过滤无法掩盖泄漏。
STUB = r'''
exec 3>&2 4>&1
adb() {
    printf 'adb %s\n' "$*" >&3
    [[ $# == 2 && $1 == shell && $2 == -T ]] || return 2
    /bin/bash -s >&4 2>&4
}
getprop() { query getprop "$@"; }
settings() { query settings "$@"; }
wm() { query wm "$@"; }
dumpsys() { query dumpsys "$@"; }
awk() { /usr/bin/awk "$@"; }
query() {
    printf '%s\n' "$*" >&3
    printf 'private device error\n' >&2
    case "$*" in
        MOCK_REPLIES
        *) return 2 ;;
    esac
}
export -f getprop settings wm dumpsys awk query
source "$1"
'''


class InspectGlassTests(TestCase):
    def snapshot(self, replies, failed=()):
        cases = '\n'.join(f"{quote(cmd)}) printf '%s\\n' {quote(value)}; return {int(cmd in failed)} ;;"
                          for cmd, value in replies.items())
        result = subprocess.run(['/bin/bash', '-c', STUB.replace('MOCK_REPLIES', cases), 'mock', SCRIPT],
                                env={'PATH': '/nonexistent'}, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertCountEqual(result.stderr.splitlines(), ['adb shell -T', *replies])
        self.assertEqual(result.stderr.splitlines()[1], MAGIC)
        return result.stdout.splitlines()

    def test_only_magic_11(self):
        for version in ('', 'Android', 'MagicOS_10', 'private MagicOS_11', 'MagicOS_11.0\nprivate'):
            with self.subTest(version=version):
                self.assertEqual(self.snapshot({MAGIC: version}), ['glass=skipped'])
        self.assertEqual(self.snapshot({MAGIC: 'MagicOS_11'}, failed=[MAGIC]), ['glass=skipped'])

    def test_read_only_and_device_filter(self):
        self.assertEqual(self.snapshot(QUERIES), [
            'Blur supported on device: true', 'Blur enabled: false',
            'systemui_current_transparent_mode=1', 'system_current_transparent_mode=1',
            'TRANSPARENCY_MAIN_SWITCH=0', 'transparency_material=2', 'transparency_value=60',
            'blur_force_close=0', 'sf.hwui.viewBlurBackground=1',
            'magic_agp_window_blur_effect_enable=0', 'init.svc.AGPService=running',
            'mWindowHasBlurs: false', 'mIsWindowBlur: false', 'mIsUseTwiceBlur: true',
            'isSupportRealTimeBlurOnKeyguard: false'])

    def test_missing_hidden_and_malformed(self):
        replies = dict(zip(QUERIES, [
            'MagicOS_11', 'private Blur supported on device: true\nBlur enabled: false private',
            'null', '1\nprivate', '2', '2private', '123456789012345', '',
            'private:1', '1\n0', 'running private',
            'private mWindowHasBlurs: false\nmIsWindowBlur: false private\n'
            'mIsUseTwiceBlur: 1\nisSupportRealTimeBlurOnKeyguard: private',
        ], strict=True))
        unknown = ['Blur supported on device: unknown', 'Blur enabled: unknown',
                   *(f'{key.split()[-1]}=unknown' for key in list(QUERIES)[2:-1]),
                   'mWindowHasBlurs: unknown', 'mIsWindowBlur: unknown', 'mIsUseTwiceBlur: unknown',
                   'isSupportRealTimeBlurOnKeyguard: unknown']
        self.assertEqual(self.snapshot(replies), unknown)
        self.assertEqual(self.snapshot(QUERIES, failed=set(QUERIES) - {MAGIC}), unknown)

    def test_valid_boolean_properties_and_service(self):
        replies = {**QUERIES, 'getprop sf.hwui.viewBlurBackground': 'true',
                   'getprop magic_agp_window_blur_effect_enable': 'false',
                   'getprop init.svc.AGPService': 'restarting'}
        self.assertEqual(self.snapshot(replies)[-7:-4], [
            'sf.hwui.viewBlurBackground=true', 'magic_agp_window_blur_effect_enable=false',
            'init.svc.AGPService=restarting'])

    def test_multiple_notifications_and_partial_dump(self):
        replies = {**QUERIES, UI: 'mWindowHasBlurs: true\nmIsWindowBlur: false\nmIsWindowBlur: true'}
        self.assertEqual(self.snapshot(replies)[-4:], [
            'mWindowHasBlurs: true', 'mIsWindowBlur: unknown', 'mIsUseTwiceBlur: unknown',
            'isSupportRealTimeBlurOnKeyguard: unknown'])
