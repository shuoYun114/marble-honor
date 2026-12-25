"""在真实 r46 的 RRO 上检查网络定位包名，不能顺带更改其他定位资源。"""
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from build_about_overlay import tool
from build_r46_overlays import verify_signed
from build_r47_location import build, UNSIGNED
from prepare_dsu_r18 import WORK


def resources(apk):
    dump = tool('aapt2', 'dump', 'resources', apk)
    return dict(re.findall(r'resource 0x[\da-f]+ (\w+/\w+)\n\s+\(\) (.+)', dump))


@unittest.skipUnless((WORK / 'r46-compat-trial/system.img').is_file() and shutil.which('aapt2')
                     and shutil.which('dump.erofs'), '需 r46、aapt2 和 EROFS 工具')
class LocationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        old = root / 'frameworkResOverlay.apk'
        old.write_bytes(subprocess.check_output(['dump.erofs', '--cat',
            '--path=/product_h/overlay/frameworkResOverlay.apk', WORK / 'r46-compat-trial/system.img']))
        cls.original = resources(old)
        cls.candidate = root / 'overlay'
        cls.apk = build(cls.candidate)

    @unittest.skipUnless(shutil.which('apksigner'), '需 Android 签名工具')
    def test_unsigned_rejected(self):
        with self.assertRaises(subprocess.CalledProcessError):
            verify_signed(self.apk, self.apk, pins=UNSIGNED)

    def test_network_target(self):
        key = 'string/config_networkLocationProviderPackageName'
        self.assertEqual(self.original[key], '"com.hihonor.lbs"')
        active = self.original | resources(self.apk)
        self.assertEqual(active[key], '"com.qualcomm.location"')
        self.assertEqual(active['bool/config_enableNetworkLocationOverlay'], 'false')
        self.assertEqual(active['string/config_geocoderProviderPackageName'], '"com.hihonor.lbs"')
        self.assertEqual(active['string/config_fusedLocationProviderPackageName'], '"com.android.location.fused"')

    def test_single_static_resource(self):
        self.assertEqual(resources(self.apk), {'string/config_networkLocationProviderPackageName':
                                               '"com.qualcomm.location"'})
        xml = tool('aapt2', 'dump', 'xmltree', self.apk, '--file', 'AndroidManifest.xml')
        self.assertIn('targetPackage(0x01010021)="android"', xml)
        self.assertIn('isStatic(0x0101055a)=true', xml)
        self.assertIn('priority(0x0101001c)=570', xml)
        self.assertIn('hasCode(0x0101000c)=false', xml)
        with ZipFile(self.apk) as jar:
            self.assertCountEqual(jar.namelist(), ['AndroidManifest.xml', 'resources.arsc'])
