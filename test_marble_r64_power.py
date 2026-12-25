"""Exercise the candidate files on the host. A phone is never needed."""
from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import marble_r65 as r
import marble_r64 as legacy
from marble_image import Image
from test_marble_freezer_commit import ControllerQueue
from test_marble_freezer_serial import decode
from test_marble_sync import STUBS
from test_marble_refresh_verify import STUB, SETTINGS
from test_marble_charge_reply import BROADCAST


class Freeze(unittest.TestCase):
    def test_waiting_binder(self):
        base = Image(r.BASE).dump(r.MAGIC)
        jar = Image(r.OUT / r.NAME).dump(r.MAGIC)
        self.assertEqual(jar, legacy.freezer(base))
        with ZipFile(BytesIO(jar)) as new, ZipFile(BytesIO(base)) as old:
            self.assertEqual(new.namelist(), old.namelist())
            self.assertEqual([n for n in old.namelist() if new.read(n) != old.read(n)], ['classes.dex'])
            dex = new.read('classes.dex')
            original = old.read('classes.dex')
        self.assertEqual(len(dex), len(original))
        self.assertEqual(dex[0x7672da:], original[0x7672da:])
        self.assertEqual(dex[0x56c1e0:0x76728a], original[0x56c1e0:0x76728a])
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'classes.dex'
            path.write_bytes(dex)
            subprocess.run(['dexdump','-c',path], check=True, capture_output=True)
            subprocess.run(['java','-cp','/usr/share/java/jadx/lib/jadx-1.5.6-all.jar',
                            legacy.ASSETS/'VerifyFreeze.java',path], check=True)
            with subprocess.Popen(['dexdump', '-d', path], stdout=subprocess.PIPE) as proc:
                lines = [line.decode() for line in proc.stdout if line.startswith((b'7672', b'56c1', b'56ba'))]
            self.assertEqual(proc.returncode, 0)
        code = {line[:6]:line.split('|')[-1] for line in lines}
        self.assertIn('"Binder.Pged"', code['76728a'])
        self.assertIn('ServiceManager;.checkService:',code['76728e'])
        self.assertIn('move-result-object v2',code['767294'])
        self.assertIn('if-eqz v2, 0044',code['767296'])
        self.assertIn('0044: return-void',code['7672f4'])
        self.assertIn('goto 0037',code['76729a'])
        self.assertIn('0037: iget-object',code['7672da'])
        self.assertIn('connectPgedBinder:()V',code['56c1d2'])
        self.assertIn('mPgedBinder:',code['56c1d8'])
        self.assertIn('if-nez v1, 0012',code['56c1dc'])
        self.assertIn('monitor-exit v0',code['56c1e0'])
        self.assertIn('0012: invoke-static',code['56c1e8'])
        self.assertIn('ServiceManager;.checkService:',code['56baa2'])
        with self.assertRaises(ValueError):
            legacy.freezer(jar)

    def test_message_then_thaw(self):
        queue = ControllerQueue(*decode(Image(r.OUT / r.NAME).dump('system/framework/services.jar'),typed=True))
        queue.schedule(100)
        early = queue.dequeue()
        queue.extend(10000)
        queue.dispatch(early)
        self.assertFalse(queue.binder or queue.record.frozen)
        queue.dispatch(queue.dequeue())
        self.assertTrue(queue.record.frozen and queue.binder)
        queue.thaw()
        self.assertFalse(queue.record.frozen or queue.binder or queue.optimizer.mFrozenProcesses)


class Workers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        image = Image(r.BASE)
        cls.original = image.dump(r.SCRIPT)
        released = Image(r.OUT / r.NAME)
        cls.worker = released.dump(r.SCRIPT).decode()
        cls.init = released.dump(r.RC).decode()
        if cls.worker.encode() != r.workers(r.SCRIPT, cls.original) or cls.init.encode() != r.workers(r.RC, image.dump(r.RC)):
            raise AssertionError('r65 ZIP and generated workers differ')

    def run_worker(self, extra='', mode='', seconds=20):
        stub = STUBS + STUB + SETTINGS + BROADCAST + '''
set -- ''' + mode + '''
getprop() {
    case $1 in
        debug.tracing.screen_state) log screen; screen ;;
        debug.tracing.plug_type) log plug; plug ;;
        persist.sys.hn_screen_freq) echo 2 ;;
        persist.sys.marble.r45_defaults_seeded|sys.boot_completed) echo 1 ;;
        msc.agp.screen_default_freq) echo 2 ;;
        *) exit 92 ;;
    esac
}
sleep() {
    clock=$((clock+$1))
    if [ "$clock" -ge ''' + str(seconds) + ''' ]; then echo timer >&3; exit 0; fi
}
''' + extra + '\n'
        result = subprocess.run(['bash'], input=stub+self.worker, text=True, capture_output=True,
                                check=True, timeout=5)
        return result.stderr.splitlines()

    def test_init(self):
        subprocess.run(['sh','-n'],input=self.worker,text=True,check=True)
        self.assertEqual(self.worker.split('# Marble MagicOS')[0].encode(),self.original.split(b'# Marble MagicOS')[0])
        self.assertEqual(self.init.count('    oneshot'),4)
        self.assertIn('on property:gsm.sim.state=* && property:sys.boot_completed=1', self.init)
        for prop in ['debug.tracing.plug_type=*','debug.tracing.screen_state=2',
                     'persist.sys.hn_screen_freq=*','init.svc.surfaceflinger=running']:
            self.assertIn('on property:'+prop+' && property:sys.boot_completed=1',self.init)
        self.assertNotIn('service call SurfaceFlinger 1035', self.worker)

    def test_sleep_and_wake(self):
        for state in (1,3,4):
            asleep=self.run_worker('screen() { echo '+str(state)+'; }',seconds=300)
            self.assertNotIn('timer',asleep)
            self.assertEqual(asleep.count('0 screen'),1)
        active=self.run_worker(seconds=300)
        self.assertEqual(active.count('0 screen'),60)
        self.assertEqual(active.count('0 0 get secure hw_screen_freq'),60)
        self.assertEqual(self.run_worker('screen() { return 1; }',seconds=10).count('0 screen'),2)

    def test_smart_and_fixed(self):
        for mode, low, high in ((0,60,60),(1,120,120),(2,60,120),(3,90,90)):
            log=self.run_worker(f'freq() {{ echo {mode}; }}\nscreen() {{ echo 1; }}')
            self.assertIn(f'0 0 put system min_refresh_rate {low}.0',log)
            self.assertIn(f'0 0 put system peak_refresh_rate {high}.0',log)
            self.assertNotIn('timer',log)

    def test_retries_and_user_change(self):
        log=self.run_worker('''
save_rate() { [ "${clock:-0}" -ge 2 ]; }
current_user() { if [ "${clock:-0}" -lt 2 ]; then echo 0; else echo 10; fi; }
freq() { if [ "$1" = 0 ]; then echo 1; else echo 3; fi; }
''')
        self.assertIn('0 0 put system min_refresh_rate 0.0',log)
        self.assertIn('0 10 put system peak_refresh_rate 90.0',log)
        self.assertNotIn('0 0 put system peak_refresh_rate 120.0',log)

    def test_charge(self):
        unplugged = self.run_worker('plug() { echo 0; }','charge',300)
        self.assertNotIn('timer',unplugged)
        self.assertEqual(unplugged.count('0 plug'),2)
        self.assertFalse(any('battery' in line for line in unplugged))
        self.assertEqual([line.split()[-1] for line in unplugged if 'broadcast ' in line],['0'])
        plugged=self.run_worker('plug() { if [ "$TICK" -lt 8 ]; then echo 2; else echo 0; fi; }','charge')
        self.assertEqual([line.split()[-1] for line in plugged if 'broadcast ' in line],['3','3','0'])
        self.assertNotIn('timer', plugged)
        retry=self.run_worker('plug() { echo 0; }\nfinish_broadcast() { [ "$TICK" -ge 2 ] && echo "Broadcast completed: result=0"; }','charge')
        self.assertEqual([line.split()[0] for line in retry if 'broadcast ' in line],['0','2'])

    def test_failed_write_or_service_unavailable_while_asleep(self):
        for stub in ['save_rate() { return 1; }', 'service() { return 1; }']:
            log = self.run_worker(stub + '\nscreen() { echo 1; }', seconds=300)
            self.assertNotIn('timer',log)
            self.assertEqual(log.count('0 screen'),1)

    def test_wake_reconciles_old_fixed_range(self):
        log = self.run_worker('written_min=119.88\nwritten_peak=119.88\nfreq() { echo 2; }')
        self.assertIn('0 0 put system min_refresh_rate 60.0',log)
        self.assertFalse(any('put system peak_refresh_rate' in row for row in log))

    def test_idle_timer(self):
        base=Image(r.BASE,'vendor').dump('build.prop')
        updated=r.display_properties(base)
        self.assertEqual(updated.replace(b'debug.sf.set_idle_timer_ms=1000',b'debug.sf.set_idle_timer_ms=0'),base)
        self.assertIn(b'debug.sf.set_idle_timer_ms=1000\n',updated)
        self.assertIn(b'ro.surface_flinger.set_touch_timer_ms=200\n',updated)

    def test_released_vendor_scope(self):
        import marble_honor276 as honor
        source = Image(r.BASE, 'vendor')
        vendor = Image(r.OUT / r.NAME, 'vendor')
        for path in (*honor.PINS, 'etc/selinux/vendor_mac_permissions.xml'):
            self.assertEqual(vendor.dump(path), source.dump(path))
        original = source.dump('build.prop')
        self.assertEqual(vendor.dump('build.prop'), r.display_properties(original))
        with self.assertRaises(ValueError):
            r.display_properties(original + b' ')
