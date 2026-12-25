import subprocess
import unittest
from pathlib import Path
import marble_idle276 as idle


class Idle276(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = (Path(__file__).resolve().parent / 'marble-r64/fixtures/idle276'
                   / Path(idle.SCRIPT).name).read_bytes()
        cls.new = idle.patch(cls.old)

    def replay(self, data, state):
        loop = data.decode().split('FREQ_NEXT=0\n')[-1].rsplit('\nfi', 1)[0]
        stub = '''TICK=0
FREQ_NEXT=0
getprop() { echo poll:$TICK >&3; ''' + state + '''; }
sync_refresh() { echo sync:$TICK; }
sleep() { if [ "$TICK" -ge 300 ]; then exit 0; fi; }
exec 3>&1
'''
        return subprocess.check_output(['bash'], input=stub+loop, text=True, timeout=5).splitlines()

    def test_screen_off(self):
        for state in (1, 3, 4):
            old, new = [self.replay(data, f'echo {state}') for data in (self.old, self.new)]
            self.assertEqual([line for line in new if line.startswith('sync:')], [f'sync:{t}' for t in range(0,300,30)])
            self.assertEqual((len(old),len(new)), (300,110))

    def test_active_unknown_and_wake(self):
        for state in ('echo 2','return 1','echo unknown'):
            self.assertEqual(self.replay(self.old,state),self.replay(self.new,state))
        for wake in range(1, 8):
            log = self.replay(self.new, f'if [ "$TICK" -lt {wake} ]; then echo 1; else echo 2; fi')
            self.assertIn(f'sync:{wake+2}',log)

    def test_other_workers(self):
        self.assertEqual(self.old.split(b'refresh_due()')[0], self.new.split(b'refresh_due()')[0])
        self.assertEqual(idle.sha256(self.new).hexdigest(),idle.TARGET)
        subprocess.run(['bash','-n'],input=self.new,check=True)
        with self.assertRaises(ValueError):
            idle.patch(self.new)
