from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

import build_r50_about as about
from stage_r45_product import ABOUT_R45_SHA256


def tree(apk, path):
    return about.tool('aapt2', 'dump', 'xmltree', apk, '--file', path)


@unittest.skipUnless(about.IMAGE.is_file(), '需 r50 系统预检镜像')
class AboutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.current = about.build(Path(tmp.name) / 'candidate')
        cls.previous = about.WORK / 'r45/about/MarblePortAboutR45.apk'

    def test_preserve_settings(self):
        self.assertEqual(sha256(self.previous.read_bytes()).hexdigest(), ABOUT_R45_SHA256)
        old = tree(self.previous, about.PORT_INFO_PATH)
        field = 'summary(0x010101e9)="r45" (Raw: "r45")'
        self.assertEqual(old.count(field), 1)
        self.assertEqual(tree(self.current, about.PORT_INFO_PATH), old.replace(field, field.replace('r45', 'r50')))

    def test_only_ram_color_added(self):
        old = tree(self.previous, about.PORT_MAP_PATH)
        new = tree(self.current, about.PORT_MAP_PATH)
        self.assertTrue(new.startswith(old))
        self.assertEqual([line.strip() for line in new[len(old):].splitlines()], [
            'E: item (line=3)',
            'A: target="color/smart_ram_card_color" (Raw: "color/smart_ram_card_color")',
            'A: value=#00000000'])

    def test_static_settings_overlay(self):
        manifest = tree(self.current, 'AndroidManifest.xml')
        for field in ('package="local.marble.port.about.r50"', 'priority(0x0101001c)=600',
                      'targetPackage(0x01010021)="com.android.settings"', 'hasCode(0x0101000c)=false',
                      'resourcesMap(0x01010609)=@0x80010001', 'isStatic(0x0101055a)=true'):
            self.assertIn(field, manifest)
        resources = about.tool('aapt2', 'dump', 'resources', self.current)
        self.assertEqual(re.findall(r'resource 0x\w+ (\S+)', resources),
                         ['xml/port_device_info_settings', 'xml/port_resources_map'])

    def test_refuse_overwrite(self):
        with self.assertRaises(FileExistsError):
            about.build(self.current.parent)
