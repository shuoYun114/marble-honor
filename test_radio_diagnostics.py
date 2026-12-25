"""仅回放合成的 RILJ 日志，不读取设备。"""
import os
import subprocess
from unittest import TestCase

from test_inspect_r46_sms import filtered


class RadioLogTests(TestCase):
    prefix = '12-17 01:02:03.456  100  101 I RILJ: '
    events = {
        'serviceDied': 'HIDL_DEATH',
        'handleMessage: EVENT_RADIO_PROXY_DEAD cookie = 17, service = RADIO, service cookie = 19': 'HIDL_DEATH_MESSAGE',
        'Service MESSAGING has died.': 'AIDL_DEATH',
        'handleMessage: EVENT_AIDL_PROXY_DEAD cookie = 17, service = SIM, cookie = 19': 'AIDL_DEATH_MESSAGE',
        'Ignore stale EVENT_AIDL_PROXY_DEAD for service SIM': 'AIDL_DEATH_STALE',
    }

    def test_strict_fields(self):
        lines = []
        for text, event in self.events.items():
            good = self.prefix + text + ' [PHONE1]'
            self.assertEqual(filtered(good), ['01:02:03.456 slot=1 ' + event])
            lines.extend([good + ' private', good.replace('[PHONE1]', '[PHONE2]'),
                          good.replace('I RILJ:', 'I OTHER:'), good.replace('I RILJ:', 'E RILJ:'),
                          good.replace('RILJ: ', 'RILJ: extra ')])
        lines.extend([self.prefix + 'Service PRIVATE has died. [PHONE0]',
                      self.prefix + 'Ignore stale EVENT_AIDL_PROXY_DEAD for service PRIVATE [PHONE1]'])
        self.assertEqual(filtered('\n'.join(lines)), [])

    def test_snapshot(self):
        script = r'''
        dumpsys() { return 0; }
        logcat() {
            while [[ $# -gt 0 && $1 != -e ]]; do shift; done
            [[ $# -ge 2 ]] || return 2
            printf '%s\n' "$FILTER_INPUT" | grep -E "$2" || [[ $? == 1 ]]
        }
        adb() { bash -c "$3"; }
        export -f adb logcat dumpsys
        source ./inspect_r46_sms.sh snapshot
        '''
        env = dict(os.environ, FILTER_INPUT='\n'.join(self.prefix + t + ' [PHONE0]' for t in self.events))
        out = subprocess.check_output(['bash', '-c', script], text=True, env=env)
        self.assertEqual(out.splitlines(), ['01:02:03.456 slot=0 ' + e for e in self.events.values()])
