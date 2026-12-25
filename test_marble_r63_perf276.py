from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

import marble_perf276 as perf


class Perf276(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parent / 'marble-r64/fixtures/perf276'
        cls.original = {p: (root / p).read_bytes() for p in perf.FILES}
        cls.result = {p: perf.patch(p, b) for p, b in cls.original.items()}

    def test_pins_and_syntax(self):
        for files, pins in ((self.original, perf.ORIGINAL), (self.result, perf.TARGET)):
            self.assertEqual({p: perf.sha256(v).hexdigest() for p, v in files.items()}, pins)
        for p, b in self.result.items():
            if p.endswith('.sh'):
                subprocess.run(['bash', '-n'], input=b, check=True)

    def test_display(self):
        props = self.result['build.prop'].splitlines()
        for key in (b'debug.sf.disable_client_composition_cache=0', b'debug.sf.latch_unsignaled=0',
                    b'debug.sf.auto_latch_unsignaled=1', b'vendor.display.enable_optimize_refresh=0',
                    b'debug.sf.predict_hwc_composition_strategy=0'):
            self.assertEqual([line for line in props if line.startswith(key.split(b'=')[0]+b'=')], [key])

    def test_cpuset(self):
        for path in perf.SOC:
            for group in ('foreground', 'background', 'system-background', 'top-app'):
                self.assertNotIn(f'/dev/cpuset/{group}/cpus'.encode(), self.result[path])
            self.assertIn(b'/proc/sys/walt/sched_boost', self.result[path])
            self.assertIn(b'/dev/cpuset/foreground/boost/cpus', self.result[path])

    def test_zram_boot_and_charger(self):
        early = self.result[perf.EARLY].decode()
        late = self.result[perf.LATE].decode().split('function configure_read_ahead_kb_values')[0]
        for ram, size in [(3700000, '2048M'), (7600000, '4096M'), (15500000, '4096M')]:
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'meminfo').write_text(f'MemTotal:       {ram} kB\n')
                (root / 'initstate').write_text('0\n')
                for script in [early, late+'\nconfigure_zram_parameters', early]:
                    script = script.replace('/sys/block/zram0/', './').replace('/proc/meminfo', './meminfo')
                    fake = 'mkswap() { echo format >> actions; echo 1 > initstate; }\nswapon() { echo "$*" >> actions; }\n'
                    subprocess.run(['bash'], input=fake+script, text=True, cwd=tmp, check=True)
                self.assertEqual((root / 'actions').read_text(), 'format\n/dev/block/zram0 -p 32758\n')
                self.assertEqual((root / 'disksize').read_text().strip(), size)
                self.assertEqual((root / 'comp_algorithm').read_text().strip(), 'lz4')
