"""直接使用 r52 脚本，模拟命令退出成功而 Binder 回执失败的情况。"""
from unittest import TestCase
from unittest.mock import patch

import marble_refresh_reply as reply
import test_marble_sync as harness
from stage_r50_system import WORK, read


class ReplyTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = read(WORK / 'r52-daily-trial/system.img', reply.PATH)
        cls.new = reply.patch(cls.old)

    def run_script(self, script, command, extra=''):
        stub = '''
service() {
    if [ "$1" = check ]; then ready; return; fi
    log "$@"
    if [ "$TICK" -lt 5 ]; then
        %s
    else
        printf 'Result: Parcel(NULL)\\r\\n'
    fi
}
''' % command
        with patch.object(harness, 'SCRIPT', script):
            return harness.run(10, stub + extra)

    def test_error_with_zero_exit(self):
        failure = '''echo 'Result: Parcel(Error: 0xffffffffffffffea "Invalid argument")' '''
        old = self.run_script(self.old, failure)
        self.assertEqual(harness.events(old, harness.SF), [(0, '0')])
        for command in (failure, 'true', "echo 'Result: Parcel(NULL) extra'", "echo 'Result: Parcel(NULL)'; return 1",
                        "printf 'failure\\nResult: Parcel(NULL)\\n'"):
            with self.subTest(command=command):
                log = self.run_script(self.new, command)
                self.assertEqual(harness.events(log, harness.SF), [(0, '0'), (2, '0'), (6, '0')])
                self.assertEqual(harness.events(log, 'put system min_refresh_rate '), [(6, '60.0')])
                self.assertEqual(harness.events(log, 'put system peak_refresh_rate '), [(6, '60.0')])
                self.assertEqual(harness.events(log, harness.BROADCAST), [(0, '3'), (6, '3')])

    def test_change_during_retry(self):
        log = self.run_script(self.new, 'echo failed', 'freq() { if [ "$TICK" = 0 ]; then echo 0; else echo 3; fi; }')
        self.assertEqual(harness.events(log, harness.SF), [(0, '0'), (2, '2'), (6, '2')])
        self.assertEqual(harness.events(log, 'put system peak_refresh_rate '), [(6, '90.0')])

    def test_success_and_scope(self):
        log = self.run_script(self.new, "echo 'Result: Parcel(NULL)'")
        self.assertEqual(harness.events(log, harness.SF), [(0, '0')])
        self.assertEqual(self.new.replace(reply.NEW, reply.OLD), self.old)
        for invalid in (self.new, self.old[:-1]):
            with self.assertRaises(ValueError):
                reply.patch(invalid)
