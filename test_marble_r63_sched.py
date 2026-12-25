"""Verify Wave 3B scheduling/property patches against real r59/r63 artifacts."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

import marble_framework_r62 as framework_r62
import marble_glass as glass
import marble_region_r63 as region
import marble_sched_r63 as sched
from marble_phone_metadata import _policies
from stage_r45_system import _replace_once
from stage_r50_system import read

ROOT = Path(__file__).resolve().parent
BASE = ROOT / 'linux-dsu/r59-connect'
UNSAFE_SCRIPT_TOKENS = (
    b'sconfig', b'thermal_message', b'persist.sys.performance', b'performance_pro',
    b'persist.marble.hook.disable_thermal',
)


class Scheduler(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = read(BASE / 'vendor.img', sched.PATH)
        cls.result = sched.patch(cls.source)
        cls.odm = read(BASE / 'odm.img', sched.ODM_PROP_PATH)
        cls.system_base = read(BASE / 'system.img', glass.PROP)
        # Build the r63 pre-bitmap system/build.prop from pinned stages.
        prop = glass.patch(cls.system_base)
        prop = _replace_once(prop, b'ro.product.locale=en-US\n', region.LOCALE, glass.PROP)
        cls.system_prop = prop

    def test_masks(self):
        init = read(BASE / 'system.img', 'system/etc/init/hw/init.rc').decode()
        groups = set(re.findall(r'^\s*mkdir /dev/cpuset/(\S+)', init, re.M))
        writes = re.findall(rb'write /dev/cpuset/(\S+)/cpus (\S+)', self.result)
        self.assertEqual(len(writes), len(sched.MASKS))
        self.assertEqual({g.decode(): m.decode() for g, m in writes}, sched.MASKS)
        self.assertLessEqual(sched.MASKS.keys(), groups)
        for group in ('boost-app', 'h-foreground', 'h-background', 'foreground/boost'):
            self.assertNotIn(('/dev/cpuset/' + group + '/').encode(), self.result)
        profiles = json.loads(read(BASE / 'system.img', 'system/etc/task_profiles.json'))
        paths = {action['Params']['Path'] for profile in profiles['Profiles']
                 for action in profile['Actions'] if action['Name'] == 'JoinCgroup'
                 and action['Params']['Controller'] == 'cpuset'}
        honor = {'boost', 'high-fg', 'low-fg', 'low-bg', 'vip', 'audio', 'graphics'}
        self.assertLessEqual(honor, sched.MASKS.keys())
        self.assertLessEqual(honor, paths)

    def test_topology(self):
        config = ElementTree.fromstring(read(BASE / 'vendor.img', 'etc/perf/targetconfig.xml'))
        ukee, = [item for item in config if item.find('./*[@Target="ukee"]') is not None]
        self.assertEqual([int(c.get('NumCores')) for c in ukee.findall('ClustersInfo')], [4, 3, 1])
        for group, mask in sched.MASKS.items():
            lo, hi = map(int, mask.split('-'))
            self.assertTrue(0 <= lo <= hi <= 7)
            if group in ('low-fg', 'system-background', 'background', 'low-bg', 'restricted'):
                self.assertLess(hi, 7)

    def test_only_boot_cpuset_changed(self):
        self.assertEqual(sha256(self.result).hexdigest(), sched.TARGET)
        with self.assertRaises(ValueError):
            sched.patch(self.source + b' ')
        def outside(data):
            return [line for line in data.splitlines()
                    if b'/dev/cpuset/' not in line and b'# Boot snapshot.' not in line]
        self.assertEqual(outside(self.source), outside(self.result))
        self.assertIn(b'/thermal_message/sconfig 1144', self.result)

    def test_refresh_scripts_real_pins_and_no_unsafe_toggles(self):
        # Real r59 source from the pinned image, not the stale root helper copy.
        r59_script = read(BASE / 'system.img', region.SCRIPT)
        self.assertEqual(sha256(r59_script).hexdigest(), region.SOURCE)
        # Current r63 policy output through the existing region apply path.
        with TemporaryDirectory() as td:
            root = Path(td)
            for path in (region.PROP, region.SCRIPT, region.FALLBACK, region.RC):
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(read(BASE / 'system.img', path))
            prop = root / glass.PROP
            prop.write_bytes(glass.patch(prop.read_bytes()))
            region.apply(root)
            current_script = (root / region.SCRIPT).read_bytes()
            region_prop = (root / region.PROP).read_bytes()
        self.assertEqual(sha256(current_script).hexdigest(), region.SCRIPT_TARGET)
        self.assertEqual(sha256(region_prop).hexdigest(), region.TARGET)
        self.assertNotEqual(sha256(r59_script).hexdigest(), region.SCRIPT_TARGET)
        for name, script in (('r59', r59_script), ('r63-current', current_script)):
            with self.subTest(script=name):
                for token in UNSAFE_SCRIPT_TOKENS:
                    self.assertNotIn(token, script)

    def test_odm_and_system_property_patches(self):
        self.assertEqual(sha256(self.odm).hexdigest(), sched.ODM_PROP_SOURCE)
        self.assertEqual(sha256(self.system_prop).hexdigest(), sched.SYSTEM_PROP_SOURCE)
        odm = sched.patch_odm_prop(self.odm)
        system = sched.patch_system_prop(self.system_prop)
        self.assertEqual(sha256(odm).hexdigest(), sched.ODM_PROP_TARGET)
        self.assertEqual(sha256(system).hexdigest(), sched.SYSTEM_PROP_TARGET)
        self.assertEqual(odm, self.odm.replace(b'persist.sys.performance_pro.enable=1\n',
                                               b'persist.sys.performance_pro.enable=0\n'))
        self.assertIn(b'persist.sys.performance.enable=0\n', odm)
        self.assertEqual(odm.count(b'persist.sys.performance_pro.enable=0\n'), 1)
        self.assertNotIn(b'persist.sys.performance_pro.enable=1\n', odm)
        for line in (b'persist.sys.iaware.switch.BitmapDeocodeCache=true\n',
                     b'persist.sys.iaware.size.BitmapDeocodeCache=4096\n'):
            self.assertEqual(system.count(line), 1)
            self.assertNotIn(line, self.system_prop)
        self.assertTrue(system.endswith(b'# end of file\n'))
        self.assertEqual(system.replace(sched.BITMAP_LINES, b''), self.system_prop)
        for token in (b'msc.perf.fas_enable', b'persist.sys.iaware.jpg_sample_adapt',
                      b'persist.sys.iaware.appboost.switch',
                      b'persist.sys.iaware.appscenerecog.switch',
                      b'persist.sys.iaware.game_status_touch_boost'):
            self.assertNotIn(token, system)

    def test_property_guards_reject_duplicates_and_incompatible_values(self):
        odm = self.odm
        def rejects(data):
            with patch.object(sched, 'ODM_PROP_SOURCE', sha256(data).hexdigest()):
                with self.assertRaises(ValueError):
                    sched.patch_odm_prop(data)
        rejects(odm.replace(b'persist.sys.performance_pro.enable=1\n',
                            b'persist.sys.performance_pro.enable=1\npersist.sys.performance_pro.enable=1\n'))
        rejects(odm + b'persist.sys.performance.enable=0\n')
        rejects(odm.replace(b'persist.sys.performance_pro.enable=1\n',
                            b'persist.sys.performance_pro.enable=0\n'))
        rejects(odm.replace(b'persist.sys.performance.enable=0\n',
                            b'persist.sys.performance.enable=1\n'))
        rejects(odm.replace(b'persist.sys.performance_pro.enable=1\n',
                            b' persist.sys.performance_pro.enable = 1 \n'))
        rejects(odm.replace(b'persist.sys.performance_pro.enable=1\n', b''))
        # Commented lines are not active duplicates.
        commented = odm.replace(b'persist.sys.performance_pro.enable=1\n',
                                b'# persist.sys.performance_pro.enable=1\npersist.sys.performance_pro.enable=1\n')
        expected = commented.replace(b'\npersist.sys.performance_pro.enable=1\n',
                                     b'\npersist.sys.performance_pro.enable=0\n')
        with patch.object(sched, 'ODM_PROP_SOURCE', sha256(commented).hexdigest()):
            with patch.object(sched, 'ODM_PROP_TARGET', sha256(expected).hexdigest()):
                self.assertEqual(sched.patch_odm_prop(commented), expected)

        system = self.system_prop
        def rejects_system(data):
            with patch.object(sched, 'SYSTEM_PROP_SOURCE', sha256(data).hexdigest()):
                with self.assertRaises(ValueError):
                    sched.patch_system_prop(data)
        for line in (b'persist.sys.iaware.switch.BitmapDeocodeCache=true\n',
                     b'persist.sys.iaware.size.BitmapDeocodeCache=4096\n',
                     b'persist.sys.iaware.switch.BitmapDeocodeCache=false\n',
                     b'persist.sys.iaware.size.BitmapDeocodeCache=0\n'):
            rejects_system(system + line)
            rejects_system(system.replace(b'# end of file\n', line + b'# end of file\n'))
        rejects_system(system.replace(b'# end of file\n', b''))
        rejects_system(system + b'# end of file\n')
        # Commented bitmap lines do not count as duplicate definitions.
        commented = system.replace(b'# end of file\n',
                                   b'# persist.sys.iaware.switch.BitmapDeocodeCache=true\n# end of file\n')
        expected = commented.replace(b'# end of file\n', sched.BITMAP_LINES + b'# end of file\n')
        with patch.object(sched, 'SYSTEM_PROP_SOURCE', sha256(commented).hexdigest()):
            with patch.object(sched, 'SYSTEM_PROP_TARGET', sha256(expected).hexdigest()):
                self.assertEqual(sched.patch_system_prop(commented), expected)
        with patch.object(sched, 'ODM_PROP_SOURCE', sha256(odm + b' ').hexdigest()):
            with self.assertRaises(ValueError):
                sched.patch_odm_prop(odm + b' ')
        with patch.object(sched, 'SYSTEM_PROP_SOURCE', sha256(system + b' ').hexdigest()):
            with self.assertRaises(ValueError):
                sched.patch_system_prop(system + b' ')

    def test_framework_classes4_subscription_log_silence(self):
        r59_fw = read(BASE / 'system.img', framework_r62.FRAMEWORK)
        r62_fw = framework_r62.patch(framework_r62.FRAMEWORK, r59_fw)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            before_jar = root / 'before.jar'
            before_jar.write_bytes(r62_fw)
            with ZipFile(before_jar) as z:
                c4_before = z.read('classes4.dex')
            c4_after = sched.patch_framework_classes4(c4_before)
            self.assertEqual(len(c4_after), len(c4_before))
            self.assertEqual(sha256(c4_after).hexdigest(), sched.FRAMEWORK_CLASSES4_TARGET)
            self.assertEqual(_policies(c4_before), _policies(c4_after))
            dex_after = root / 'classes4_after.dex'
            dex_after.write_bytes(c4_after)
            dis = subprocess.check_output(['dexdump', '-d', dex_after]).decode('utf-8', 'replace')
            for cls in ('SubscriptionManager$VoidPropertyInvalidatedCache;',
                        'SubscriptionManager$IntegerPropertyInvalidatedCache;'):
                idx = dis.index(cls)
                end = dis.index('Class #', idx + 1)
                chunk = dis[idx:end]
                self.assertNotIn('-$$Nest$smlogd', chunk)
                self.assertIn('Failed to recompute cache key for ', chunk)
                self.assertIn('Rlog;.w:', chunk)
            patched_jar, patched_meta = sched.patch_framework_jar(r62_fw)
            self.assertEqual(sha256(patched_jar).hexdigest(), sched.FRAMEWORK_TARGET)
            self.assertEqual(sha256(patched_meta).hexdigest(), sched.FRAMEWORK_TREE_TARGET)
            with self.assertRaises(ValueError):
                sched.patch_framework_classes4(c4_before + b' ')
            with self.assertRaises(ValueError):
                sched.patch_framework_jar(r59_fw)


if __name__ == '__main__':
    unittest.main()
