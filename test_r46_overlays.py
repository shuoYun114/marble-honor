"""用 r45 实测布局和 aapt2 回读约束 r46 的胶囊位置与关于手机页。"""

import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from build_about_overlay import tool
from prepare_dsu_r18 import WORK
from build_r46_overlays import PASSWORD_ENV, build, sign, verify_signed


R45 = WORK / 'r45'
DISPLAY = R45 / 'live-sample/display_ui.txt'


@unittest.skipUnless(DISPLAY.is_file() and (R45 / 'system.img').is_file() and shutil.which('aapt2')
                     and shutil.which('dump.erofs'), '需 r45 镜像、实测布局和 aapt2')
class OverlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.ui, cls.about = build(Path(temp.name) / 'candidate')
        cls.resources = tool('aapt2', 'dump', 'resources', cls.ui)

    def test_portrait_center(self):
        dump = DISPLAY.read_text(encoding='utf-8')
        safe = int(re.search(r'mDisplayCutout=DisplayCutout\{insets=Rect\(0, (\d+) -', dump)[1])
        match = re.search(r'CapsuleParentView #### .*? t:(\d+), .*? b:(\d+), .*?g:81\(BOTTOM CENTER\)', dump)
        top, bottom = map(int, match.groups())
        self.assertEqual((safe, top, bottom), (94, 23, 94))
        delta = int(float(re.search(r'\(port\) ([0-9.]+)px', self.resources)[1]))
        self.assertGreaterEqual(top - delta, 0)
        self.assertLessEqual(abs((top + bottom) / 2 - delta - safe / 2), 0.5)

    def test_scope(self):
        self.assertEqual(re.findall(r'resource 0x\w+ (\S+)', self.resources), ['dimen/capsule_parent_margin_bottom'])
        self.assertRegex(self.resources, r'\(\) 0\.0+dp')
        self.assertNotIn('(land)', self.resources)

    def test_manifest_and_version(self):
        for name, apk, target in [('systemui', self.ui, 'com.android.systemui'),
                                  ('about', self.about, 'com.android.settings')]:
            manifest = tool('aapt2', 'dump', 'xmltree', apk, '--file', 'AndroidManifest.xml')
            self.assertIn(f'package="local.marble.port.{name}.r46"', manifest)
            self.assertIn(f'targetPackage(0x01010021)="{target}"', manifest)
            self.assertIn('priority(0x0101001c)=560', manifest)
            self.assertIn('isStatic(0x0101055a)=true', manifest)
            self.assertIn('hasCode(0x0101000c)=false', manifest)
        info = tool('aapt2', 'dump', 'xmltree', self.about, '--file', 'res/xml/port_device_info_settings.xml')
        self.assertIn('summary(0x010101e9)="r46"', info)
        self.assertIn('酷安@烁云辉霞', info)
        self.assertNotIn('summary(0x010101e9)="r45"', info)

    def test_missing_password_does_not_publish(self):
        with patch.dict(os.environ, {PASSWORD_ENV: ''}), self.assertRaisesRegex(ValueError, PASSWORD_ENV):
            sign(self.ui.parent, self.ui.parent / 'absent.jks')
        self.assertFalse((self.ui.parent / 'signed').exists())

    def test_other_certificate_is_rejected(self):
        other = 'V3.0 Signer: certificate SHA-256 digest: ' + 'a' * 64
        with patch('build_r46_overlays.tool', return_value=other), self.assertRaisesRegex(ValueError, '证书'):
            verify_signed(self.about, self.about)

    @unittest.skipUnless(shutil.which('apksigner') and shutil.which('zipalign'), '需 Android 签名工具')
    def test_r45_signed_apk_is_not_a_valid_r46_replacement(self):
        with self.assertRaisesRegex(ValueError, '签名后内容发生变化'):
            verify_signed(self.about, R45 / 'about/MarblePortAboutR45.apk')

    def test_unsigned_drift_rejected_before_signing(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root / self.ui.name).write_bytes(self.ui.read_bytes() + b'!')
            with patch.dict(os.environ, {PASSWORD_ENV: 'test'}), self.assertRaisesRegex(ValueError, 'SHA-256'):
                sign(root, root / 'absent.jks')
            self.assertFalse((root / 'signed').exists())
