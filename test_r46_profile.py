"""用现场频点和 vendor 资源独立核对 CPU 统计表，不覆盖扩容电池。"""

from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

from prepare_dsu_r18 import WORK
from stage_r46_system import TRANSFORMS


R45 = WORK / 'r45'
PATH = 'product_h/etc/xml/power_profile.xml'
LIVE = R45 / 'live-sample/batterystats_top.txt'


def values(root, name):
    return [int(x.text) for x in root.findall(f"array[@name='{name}']/value")]


@unittest.skipUnless((R45 / 'system.img').is_file() and shutil.which('dump.erofs'), '需 r45 镜像')
class PowerProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + PATH, R45 / 'system.img'])
        cls.after = TRANSFORMS.get(PATH, bytes)(cls.before)
        cls.root = ET.fromstring(cls.after)

    @unittest.skipUnless(LIVE.is_file(), '需 r45 真机频点日志')
    def test_matches_kernel(self):
        sample = LIVE.read_bytes()
        self.assertEqual(sha256(sample).hexdigest(), 'd58724e071d2a3d3baca6612bfc1c5b437a4f567089a0e817ce680289fffcf28')
        line, = [s for s in sample.decode().splitlines() if 'CPU scaling:' in s]
        policies = re.findall(r'policy(\d+): ([0-9 ]+)', line)
        self.assertEqual([p[0] for p in policies], ['0', '4', '7'])
        self.assertEqual(values(self.root, 'cpu.clusters.cores'), [4, 3, 1])
        for i, (_, freqs) in enumerate(policies):
            self.assertEqual(values(self.root, f'cpu.core_speeds.cluster{i}'), list(map(int, freqs.split())))

    def test_other_values_preserved(self):
        arrays = rb'  <array name="cpu\.[^"]+">.*?</array>'
        self.assertEqual(re.sub(arrays, b'', self.before, flags=re.S), re.sub(arrays, b'', self.after, flags=re.S))
        self.assertNotIn(b'battery.capacity', self.after)

    @unittest.skipUnless(shutil.which('aapt2') and (R45 / 'vendor.img').is_file(), '需 aapt2 和 vendor')
    def test_vendor_curve_alignment(self):
        data = subprocess.check_output(['dump.erofs', '--cat', '--path=/overlay/FrameworksResTarget_Vendor.apk',
                                        R45 / 'vendor.img'])
        self.assertEqual(sha256(data).hexdigest(), '663a6d0c10f6e3217ddc8b63803aadae26d59f0514fc65fe007ed0630987ea8f')
        with TemporaryDirectory() as d:
            apk = Path(d) / 'vendor.apk'
            apk.write_bytes(data)
            tree = subprocess.check_output(['aapt2', 'dump', 'xmltree', apk, '--file', 'res/xml/power_profile.xml'], text=True)
        curves = {key: list(map(int, re.findall(r"T: '(\d+)'", data))) for key, data in
                  re.findall(r'A: name="(cpu.core_[^"]+)"(.*?)(?=E: (?:item|array) )', tree, re.S)}
        for i in range(3):
            speeds, power = f'cpu.core_speeds.cluster{i}', f'cpu.core_power.cluster{i}'
            table = dict(zip(curves[speeds], curves[power], strict=True))
            self.assertTrue(values(self.root, speeds))
            for freq, current in zip(values(self.root, speeds), values(self.root, power), strict=True):
                lo = max((f for f in table if f <= freq), default=min(table))
                hi = min((f for f in table if f >= freq), default=max(table))
                self.assertLessEqual(table[lo], current)
                self.assertLessEqual(current, table[hi])
                expected = (table[lo] if lo == hi else
                            round(table[lo] + (freq - lo) * (table[hi] - table[lo]) / (hi - lo)))
                self.assertEqual(current, expected)
