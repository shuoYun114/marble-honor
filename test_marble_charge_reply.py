"""模拟 r53 的 am 返回值、重启、拔线和刷新率并发重试。"""
from hashlib import sha256
import subprocess
from unittest import TestCase
from unittest.mock import patch

import marble_charge_reply as charge
import marble_idle_sync
import test_marble_sync as harness
from test_marble_refresh_verify import SETTINGS, STUB, WORK, read


BROADCAST = r'''
finish_broadcast() { printf 'Broadcast completed: result=0\r\n'; }
am() {
    log "$@"
    printf 'Broadcasting: Intent { act=hihonor.intent.action.BATTERY_QUICK_CHARGE }\n'
    finish_broadcast
}
'''


class ChargeReplyTests(TestCase):
    @classmethod
    def setUpClass(cls):
        image = WORK / 'r53-stability-trial/system.img'
        # 若旧镜像已清理，从保留的 r52 脚本按原流程重放并核对 r53 固定摘要。
        cls.original = read(image, charge.PATH) if image.is_file() else marble_idle_sync.patch(harness.SCRIPT)
        cls.script = charge.patch(cls.original)

    def simulate(self, ticks, extra='', old=False):
        with patch.object(harness, 'SCRIPT', self.original if old else self.script):
            return harness.run(ticks, STUB + SETTINGS + BROADCAST + extra)

    def sent(self, *args, **kwargs):
        return harness.events(self.simulate(*args, **kwargs), harness.BROADCAST)

    def test_restart_unknown_to_zero(self):
        for stub in ('plug() { echo 0; }', 'battery() { powered 800000; }',
                     'battery() { powered 3300000 4; }'):
            with self.subTest(stub=stub):
                self.assertEqual(self.sent(16, stub, old=True), [])
                self.assertEqual(self.sent(16, stub), [(0, '0')])

    def test_restart_unknown_to_fast(self):
        self.assertEqual(self.sent(9, 'battery() { if [ "$TICK" -lt 4 ]; then return 1; fi; powered 2700000; }'),
                         [(6, '3')])
        self.assertEqual(self.sent(9, 'battery() { echo "AC powered: true"; }'), [])

    def test_zero_exit_timeout_and_missing_reply(self):
        for command in ('return 0', 'echo "Broadcast wait for finish timeout"',
                        'echo "Broadcast wait for finish timeout"; echo "Broadcast completed: result=0"',
                        'echo "Broadcast completed: result=0"; return 1',
                        'echo "Broadcast completed: result="', 'echo "Broadcast completed: result=0x9"',
                        'echo "Broadcast completed: result=--1"', 'echo "Broadcast completed: result=0garbage"',
                        'echo "Broadcast completed: result=0"; echo "Broadcast completed: result=0"'):
            with self.subTest(command=command):
                stub = '''
plug() { if [ "$TICK" = 0 ]; then echo 1; else echo 0; fi; }
finish_broadcast() {
    if [ "$TICK" -gt 0 ] && [ "$TICK" -lt 6 ]; then %s; return; fi
    echo 'Broadcast completed: result=0'
}
''' % command
                if 'return 1' not in command:
                    self.assertEqual(self.sent(12, stub, old=True), [(0, '3'), (2, '0')])
                self.assertEqual(self.sent(12, stub), [(0, '3'), (2, '0'), (4, '0'), (8, '0')])

    def test_valid_completion(self):
        for reply in ['0', '-1', '1, data="sample"', '12, extras: Bundle[{}]',
                      '-1, data="sample", extras: Bundle[{}]']:
            with self.subTest(reply=reply):
                self.assertEqual(self.sent(15, 'finish_broadcast() { echo \'Broadcast completed: result=' + reply + "'; }"),
                                 [(0, '3'), (6, '3'), (12, '3')])

    def test_latest_state_wins(self):
        stub = '''
plug() { if [ "$TICK" = 4 ]; then echo 0; else echo 1; fi; }
battery() { if [ "$TICK" -lt 4 ]; then powered 3300000; else powered 1800000; fi; }
finish_broadcast() {
    if [ "$TICK" -lt 4 ]; then echo 'Broadcast wait for finish timeout'; else echo 'Broadcast completed: result=0'; fi
}
'''
        self.assertEqual(self.sent(13, stub), [(0, '3'), (2, '3'), (4, '0'), (6, '2'), (12, '2')])

    def test_zero_backoff_and_refresh_are_independent(self):
        log = self.simulate(16, '''
plug() { echo 0; }
finish_broadcast() { return 0; }
save_rate() { [ "$TICK" -ge 5 ]; }
screen() { if [ "$TICK" -lt 3 ]; then echo 3; else echo 2; fi; }
''')
        self.assertEqual(harness.events(log, harness.BROADCAST), [(0, '0'), (2, '0'), (6, '0'), (14, '0')])
        self.assertEqual(harness.events(log, harness.SF), [(0, '0'), (3, '0'), (7, '0')])
        self.assertFalse(harness.events(log, 'battery'))

    def test_scope_and_syntax(self):
        subprocess.run(['bash', '--posix', '-n'], input=self.script, check=True)
        self.assertEqual(sha256(self.script).hexdigest(), charge.TARGET)
        self.assertEqual(self.script.count(charge.COMMAND.encode()), 1)
        self.assertEqual(self.original.split(b'detect_quick_charge()')[1].split(b'\n}')[0],
                         self.script.split(b'detect_quick_charge()')[1].split(b'\n}')[0])
        for bad in (self.script, self.original[:-1]):
            with self.assertRaises(ValueError): charge.patch(bad)
        with patch.object(charge, 'TARGET', '0'*64), self.assertRaises(ValueError): charge.patch(self.original)
