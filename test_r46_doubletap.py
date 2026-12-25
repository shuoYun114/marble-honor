"""检查实际 r46 JAR 的荣耀手势入口、小米 HIDL 参数与权限边界。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from prepare_dsu_r18 import WORK
from r46_brightness import PATH
from stage_r46_system import TRANSFORMS


IMAGE = WORK / 'r45/system.img'


def read(path, image=IMAGE):
    return subprocess.check_output(['dump.erofs', '--cat', '--path=/' + path, image])


@unittest.skipUnless(IMAGE.is_file() and shutil.which('dump.erofs') and shutil.which('dexdump'), '需 r45 镜像、dump.erofs 和 dexdump')
class DoubleTapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        src = read(PATH)
        result = TRANSFORMS[PATH](src)
        with ZipFile(BytesIO(src)) as old, ZipFile(BytesIO(result)) as new:
            cls.other_intact = all(old.read(p) == new.read(p) for p in old.namelist() if p != 'classes.dex')
            cls.check = new.testzip()
            dex = new.read('classes.dex')
        cls.methods = {}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'classes.dex'
            path.write_bytes(dex)
            subprocess.run(['dexdump', '-c', path], capture_output=True, check=True)
            with subprocess.Popen(['dexdump', '-d', path], stdout=subprocess.PIPE, text=True,
                                  errors='replace') as proc:
                current = None
                for line in proc.stdout:
                    if '|[' in line:
                        current = None
                        for name in ('EasyWakeUpManager.setGestureValue:', 'EasyWakeUpManager.setEasyWakeUpFlag:',
                                     'PickUpWakeScreenManager.updateDeviceListener:'):
                            if name in line:
                                current = cls.methods[name] = []
                    elif current is not None and '|' in line:
                        current.append(line.split('|', 1)[1].strip())
            if proc.returncode:
                raise ValueError('无法读取 r46 DEX')

    def test_honor_flag_bit(self):
        root = ET.fromstring(read('product_h/etc/xml/hn_easywakeupmotion_config.xml'))
        gesture = root.find("EasyWakeUpMotion[@name='Double_Touch']")
        self.assertEqual((gesture.get('support'), gesture.get('flag')), ('1', '0'))

    def test_call_uses_touchfeature(self):
        method = self.methods['EasyWakeUpManager.setGestureValue:']
        text = '\n'.join(method)
        self.assertIn('ITouchFeature', text)
        self.assertIn('vendor.xiaomi.hw.touchfeature' + '@' + '1.0::ITouchFeature', text)
        self.assertNotIn('FileOutputStream', text)
        self.assertIn('HwBinder;.getService:(Ljava/lang/String;Ljava/lang/String;Z)', text)
        self.assertIn('and-int/lit8', text)
        self.assertIn('#int 14 ', text)
        self.assertEqual(text.count('HwParcel;.writeInt32:'), 3)
        self.assertEqual(text.count('IHwBinder;.transact:'), 1)
        self.assertIn('HwParcel;.verifySuccess:', text)
        self.assertIn('HwParcel;.readInt32:', text)
        self.assertGreaterEqual(text.count('HwParcel;.release:()'), 2)

    @unittest.skipUnless((WORK / 'r45/vendor.img').is_file(), '需 vendor 镜像')
    def test_vendor_contract(self):
        vendor = WORK / 'r45/vendor.img'
        service = 'vendor.xiaomi.hw.touchfeature' + '@' + '1.0'
        for folder, pin in (
            ('etc/init', 'a6ac6759dbccb45bd2c44c6189a01296dec4beb2b97eceaeda8b88d0f49ff8a9'),
            ('etc/vintf/manifest', 'cac527d4be1db7671fbadcc07952a64a581849b52529d8a7c4f3506d5b7f02f5'),
            ('bin/hw', 'c69ec2a201f0db9bd940b290e60a8af19ff069ae1287f5c37bd8762723f6f520'),
            ('lib64', 'd205597b9430ea68a5642add338328d29b9da6ded7e7cbd1da5f3ba817c3c5ca'),
        ):
            files = subprocess.check_output(['dump.erofs', '--ls', '--path=/' + folder, vendor], text=True)
            name, = [line.split()[-1] for line in files.splitlines() if service in line]
            payload = read(folder + '/' + name, vendor)
            self.assertEqual(sha256(payload).hexdigest(), pin)
            if folder == 'etc/vintf/manifest':
                hal = ET.fromstring(payload).find('hal')
                self.assertEqual(hal.findtext('name') + '@' + hal.findtext('version'), service)
                self.assertEqual(hal.findtext('interface/name'), 'ITouchFeature')
                self.assertEqual(hal.findtext('interface/instance'), 'default')
        policy = read('etc/selinux/vendor_sepolicy.cil', vendor).decode()
        self.assertRegex(policy, r'\(typeattributeset hal_touchfeature_xiaomi_client \([^)]*system_server_32_0\b')
        self.assertIn('(allow hal_touchfeature_xiaomi_client hal_touchfeature_xiaomi_server (binder (call transfer)))', policy)
        self.assertIn('(allow hal_touchfeature_xiaomi_client hal_touchfeature_xiaomi_hwservice (hwservice_manager (find)))', policy)

    @unittest.skipUnless((WORK.parent / 'base/vendor_dlkm.img').is_file(), '需底包触控驱动')
    def test_mode_source(self):
        driver = read('lib/modules/goodix_core.ko', WORK.parent / 'base/vendor_dlkm.img')
        self.assertEqual(sha256(driver).hexdigest(), '747ea43892995a644fb0e2fc0b396d4a1af004e1589ded8e2e7ba95db4afbc78')
        self.assertIn(b'goodix_ts_double_tap_store', driver)

    def test_permission_check_and_pickup_remain(self):
        text = '\n'.join(self.methods['EasyWakeUpManager.setEasyWakeUpFlag:'])
        self.assertLess(text.index('enforceCallingPermission:'), text.index('setGestureValue:'))
        self.assertIn('#01fa265c', '\n'.join(self.methods['PickUpWakeScreenManager.updateDeviceListener:']))
        self.assertTrue(self.other_intact)
        self.assertIsNone(self.check)
