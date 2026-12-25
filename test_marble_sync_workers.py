"""用 r54 原镜像及两个真实 shell 进程验证两路阻塞互不影响。"""
from hashlib import sha256
from pathlib import Path
from select import select
import re
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

import marble_sync_workers as workers
import test_marble_sync as harness
from preflight_radio import IMAGE, baseline, read
from r46_erofs import inventory
from test_marble_charge_reply import BROADCAST, SETTINGS, STUB


PRELUDE = harness.STUBS + STUB + SETTINGS + BROADCAST + r'''
sleep() {
    if [ "$TICK" -ge "$STOP" ]; then exit; fi
    if [ "$TICK" = 0 ]; then
        startup=$((startup+1))
        [ "$startup" -le 10 ] || exit 91
    fi
    return 0
}
'''


class WorkerTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = read(IMAGE, workers.PATH)
        cls.rc = read(IMAGE, workers.RC)
        cls.script = workers.patch(cls.old)
        cls.updated = workers.patch_rc(cls.rc)

    def run_worker(self, charge, extra='', ticks=20):
        text = (PRELUDE + extra + f'\nSTOP={ticks}\n').encode() + self.script
        command = ['bash', '--posix', '-s', '--'] + (['charge'] if charge else [])
        output = subprocess.run(command, input=text, check=True, capture_output=True, timeout=5,
                                env={'PATH':'/usr/bin:/bin'})
        return output.stderr.decode().splitlines()

    def test_two_services_one_role_each(self):
        self.assertEqual(self.updated.split(b'service marble_refresh_sync')[0],
                         self.rc.split(b'service marble_refresh_sync')[0])
        prefix, starts = self.updated.split(b'on property:sys.boot_completed=1\n')
        self.assertEqual(starts, b'    start marble_refresh_sync\n    start marble_charge_sync\n')
        self.assertEqual(prefix.count(b'service marble_charge_sync '), 1)
        first = prefix[prefix.index(b'service marble_refresh_sync '):prefix.index(b'service marble_charge_sync ')]
        self.assertEqual(first.replace(b'marble_refresh_sync ', b'marble_charge_sync ', 1)
                         .replace(b'.sh\n', b'.sh charge\n'), workers.CHARGE)
        for data, fn, pin in ((self.old,workers.patch,workers.TARGET),(self.rc,workers.patch_rc,workers.RC_TARGET)):
            self.assertEqual(sha256(fn(data)).hexdigest(),pin)
            for bad in (data[:-1],fn(data)):
                with self.assertRaises(ValueError): fn(bad)
        for shell in (['bash','--posix'],['/bin/sh']):
            subprocess.run([*shell,'-n'], input=self.script,check=True)
        self.assertEqual(subprocess.run(['bash','-s','--','invalid'],input=self.script,timeout=2).returncode,2)

    def test_no_duplicate_init_entry(self):
        entries = []
        for part, image in baseline()[0].items():
            for path in inventory(image):
                if not path.endswith('.rc') or '/init/' not in path:
                    continue
                data = self.updated if path == workers.RC else read(image, path)
                for line in data.splitlines():
                    if re.match(rb'^\s*(service|start|stop|restart)\s+marble_(refresh|charge)_sync(\s|$)', line):
                        entries.append((part, path, *line.split()[:2]))
        self.assertCountEqual(entries, [('system', workers.RC, action, service)
            for action in (b'service',b'start') for service in (b'marble_refresh_sync',b'marble_charge_sync')])

    def test_only_original_service_runs_defaults(self):
        stubs = '''
getprop() {
    case "$1" in
        sys.boot_completed) echo 1 ;;
        persist.sys.marble.r45_defaults_seeded) log defaults; echo 1 ;;
        *) echo 0 ;;
    esac
}
'''
        self.assertEqual(harness.events(self.run_worker(False,stubs),'defaults'),[(0,'defaults')])
        self.assertEqual(harness.events(self.run_worker(True,stubs),'defaults'),[])

    def test_charge_while_display_not_ready(self):
        stub = 'ready() { echo "Service SurfaceFlinger: not found"; }'
        with self.assertRaises(subprocess.CalledProcessError):
            subprocess.run(['bash','--posix'],input=(PRELUDE+stub+'\nSTOP=6\n').encode()+self.old,
                           check=True,timeout=3,capture_output=True)
        log = self.run_worker(True, stub, 14)
        self.assertEqual(harness.events(log,harness.BROADCAST), [(0,'3'),(6,'3'),(12,'3')])
        self.assertEqual([t for t,_ in harness.events(log,'battery')], list(range(0,14,2)))
        self.assertFalse(harness.events(log,'user'))
        self.assertFalse(harness.events(log,harness.SF))

    def test_timeout_backoff_and_disconnect(self):
        log = self.run_worker(True, '''
plug() { if [ "$TICK" -lt 10 ]; then echo 1; else echo 0; fi; }
finish_broadcast() {
    if [ "$TICK" -ge 6 ] && [ "$TICK" -lt 16 ]; then echo 'Broadcast wait for finish timeout';
    else echo 'Broadcast completed: result=0'; fi
}
''', 24)
        self.assertEqual(harness.events(log,harness.BROADCAST), [(0,'3'),(6,'3'),(8,'3'),(10,'0'),(18,'0')])
        self.assertEqual(harness.events(self.run_worker(True,'plug() { echo 0; }'),harness.BROADCAST), [(0,'0')])

    def test_screen_off_wake_and_switch(self):
        log = self.run_worker(False, '''
screen() { if [ "$TICK" -lt 32 ]; then echo 3; else echo 2; fi; }
current_user() { if [ "$TICK" -lt 32 ]; then echo 0; else echo 10; fi; }
freq() { if [ "$1" = 10 ]; then echo 3; else echo 0; fi; }
''', 36)
        self.assertEqual(harness.events(log,harness.SF), [(0,'0'),(32,'2')])
        self.assertEqual([t for t,_ in harness.events(log,'0 get secure')], [0,30])
        self.assertIn('32 10 put system peak_refresh_rate 90.0',log)
        self.assertFalse(harness.events(log,'battery'))
        self.assertFalse(harness.events(log,harness.BROADCAST))

    def test_switch_while_broadcast_waits(self):
        # 命令替换捕获 stdout，通知和等待分别走 fd 3 和 stdin。用管道控制阻塞，不依赖 sleep 时长。
        stub = '''
STOP=4
freq() { if [ "$TICK" = 0 ]; then echo 0; else echo 1; fi; }
finish_broadcast() {
    echo 'hold' >&3
    read -r token || return 1
    echo 'Broadcast completed: result=0'
}
'''
        with TemporaryDirectory() as temp:
            for script,split in ((self.old,False),(self.script,True)):
                file = Path(temp) / 'run.sh'
                file.write_bytes((PRELUDE+stub).encode()+script)
                command = ['bash','--posix',str(file)]
                with subprocess.Popen(command+(['charge'] if split else []),stdin=subprocess.PIPE,
                                      stderr=subprocess.PIPE,bufsize=0) as waiter:
                    try:
                        lines = []
                        while True:
                            self.assertTrue(select([waiter.stderr],[],[],4)[0])
                            line = waiter.stderr.readline().decode().strip()
                            self.assertTrue(line)
                            if line == 'hold': break
                            lines.append(line)
                        if split:
                            display = subprocess.run(command,capture_output=True,check=True,timeout=4)
                            lines.extend(display.stderr.decode().splitlines())
                        self.assertIsNone(waiter.poll())
                        self.assertEqual(harness.events(lines,harness.SF),[(0,'0'),(1,'1')] if split else [(0,'0')])
                        waiter.stdin.write(b'release\n')
                        _,more = waiter.communicate(timeout=4)
                        self.assertEqual(waiter.returncode,0)
                        self.assertEqual(harness.events(more.decode().splitlines(),harness.SF),[] if split else [(1,'1')])
                    finally:
                        if waiter.poll() is None: waiter.kill()
