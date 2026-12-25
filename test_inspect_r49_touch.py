import subprocess
import unittest


class TouchTests(unittest.TestCase):
    def test_main_display_and_wake_key_paths(self):
        stub = r'''
        adb() { bash -s; }
        settings() { return 1; }
        cat() { return 1; }
        logcat() {
            [[ " $* " == *' PowerGroup '* ]] || return 2
            printf '%s\n' \
              'I/EasyWakeUpManager( 111): keycode: 224 minKeyCode: 131 maxKeyCode: 142 displayId: -1' \
              'I/EasyWakeUpManager( 111): keycode: 131 minKeyCode: 131 maxKeyCode: 142 displayId: 0' \
              'I/EasyWakeUpManager( 111): keycode: 131 minKeyCode: 131 maxKeyCode: 142 displayId: 1' \
              'I/EasyWakeUpManager( 111): keycode: 224 minKeyCode: 131 maxKeyCode: 142 displayId: 0 private' \
              'I/EasyWakeUpManager( 111): keycode: 2240 minKeyCode: 131 maxKeyCode: 142 displayId: 0' \
              'I/PowerGroup( 111): Waking up power group from Dozing (groupId=0, uid=1000, reason=WAKE_REASON_WAKE_KEY, details=android.policy:KEY)...' \
              'I/PowerGroup( 111): Waking up power group from Asleep (groupId=1, uid=1000, reason=WAKE_REASON_TAP, details=private)...' \
              'I/PowerGroup( 111): Waking up power group from Dozing (groupId=0, uid=1000, reason=WAKE_REASON_LIFT, details=private)...' \
              'I/PowerManagerService( 111): Waking up from Asleep (uid=1000, reason=WAKE_REASON_WAKE_MOTION, details=private)...' \
              'I/PowerManagerService( 111): Waking up from Dozing (uid=1000, reason=WAKE_REASON_TAP, details=EasyWakeUpManager)...' \
              'I/PowerManagerService( 111): Waking up from Dozing (uid=1000, reason=WAKE_REASON_APPLICATION, details=private, reason=WAKE_REASON_TAP, details=EasyWakeUpManager)...' \
              'I/PowerManagerService( 111): Waking up from Dozing (uid=1000, reason=WAKE_REASON_TAP, details=private EasyWakeUpManager)...'
        }
        export -f adb settings cat logcat
        source ./inspect_r49_touch.sh
        '''
        result = subprocess.run(['bash', '-c', stub], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            'switch=unknown', 'gesture_double_tap_enabled=unknown', 'gesture_double_tap_state=unknown',
            'policy WAKE_KEY_224', 'policy DOUBLE_TOUCH_131',
            'group0 Dozing WAKE_REASON_WAKE_KEY POLICY_KEY', 'group0 Dozing WAKE_REASON_LIFT',
            'Asleep WAKE_REASON_WAKE_MOTION', 'Dozing WAKE_REASON_TAP EASY_WAKE', 'Dozing WAKE_REASON_TAP'])

    def test_device_filter(self):
        stub = r'''
        adb() {
            [[ $1 == shell && $2 == -T && $# == 2 ]] || return 2
            bash -s
        }
        settings() {
            [[ $* == '--user current get secure wakeup_double_switch_state' ]] || return 2
            printf '1\n'
        }
        cat() {
            case "$1" in
                /sys/class/touch/touch_dev/gesture_double_tap_enabled) printf '0\n' ;;
                /sys/class/touch/touch_dev/gesture_double_tap_state) printf 'private\n' ;;
                *) return 2 ;;
            esac
        }
        logcat() {
            [[ " $* " == *' -d '* ]] || return 2
            printf '%s\n' 'W/EasyWakeUpManager( 111): TouchFeature unavailable for double tap' \
              'W/EasyWakeUpManager( 111): TouchFeature rejected double tap' \
              'W/EasyWakeUpManager( 111): TouchFeature double tap failed' \
              'W/EasyWakeUpManager( 111): TouchFeature retry settings unavailable' \
              'W/EasyWakeUpManager( 111): TouchFeature user unavailable' \
              'W/EasyWakeUpManager( 111): TouchFeature scheduling failed' \
              'W/EasyWakeUpManager( 111): TouchFeature user unavailable private' \
              'W/EasyWakeUpManager( 111): TouchFeature retry settings unavailable private' \
              'I/PowerManagerService( 111): Waking up from Awake (uid=1000, reason=WAKE_REASON_PICKUP, details=private)' \
              'I/PowerManagerService( 111): Waking up from Asleep (uid=1000, reason=WAKE_REASON_WAKE_KEY, details=private)' \
              'I/PowerManagerService( 111): Waking up from Dozing (uid=1000, reason=WAKE_REASON_TAP, details=private)' \
              'I/PowerManagerService( 111): Waking up from Asleep (uid=1000, reason=WAKE_REASON_TAP_EXTRA, details=private)' \
              'W/Other( 111): TouchFeature rejected double tap'
        }
        export -f adb logcat settings cat
        source ./inspect_r49_touch.sh
        '''
        result = subprocess.run(['bash', '-c', stub], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            'switch=1', 'gesture_double_tap_enabled=0', 'gesture_double_tap_state=unknown',
            'touch UNAVAILABLE', 'touch REJECTED', 'touch FAILED', 'touch SETTINGS_UNAVAILABLE',
            'touch USER_UNAVAILABLE', 'touch SCHEDULING_FAILED',
            'Asleep WAKE_REASON_WAKE_KEY', 'Dozing WAKE_REASON_TAP'])
