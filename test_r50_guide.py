from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_r50_guide as guide
import build_r50_guide_us as us
from test_r47_guide import next_type


def tree(apk, path):
    return guide.tool('aapt2', 'dump', 'xmltree', apk, '--file', path)


def blocks(xml):
    result = {}
    for node in re.split(r'\n\s*E: ', xml):
        if match := re.search(r':id\(0x010100d0\)=@(0x\w+)', node):
            result[match[1]] = (node.split()[0], [line.strip() for line in node.splitlines()[1:]])
    return result


@unittest.skipUnless(guide.IMAGE.is_file(), '需 r50 试验镜像')
class GuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cls.orig = root / 'guide.apk'
        cls.orig.write_bytes(guide.read(guide.IMAGE, guide.GUIDE))
        cls.tunnel = root / 'tunnel.apk'
        cls.tunnel.write_bytes(guide.read(guide.IMAGE, guide.TUNNEL))
        cls.new = guide.build(root / 'test')
        cls.conditional = us.build(root / 'conditional')

    def test_require_oversea_property(self):
        manifest = tree(self.conditional, 'AndroidManifest.xml')
        self.assertIn('requiredSystemPropertyName(0x01010565)="ro.product.locale.region"', manifest)
        self.assertIn('requiredSystemPropertyValue(0x01010566)="US"', manifest)
        self.assertIn('targetPackage(0x01010021)="com.hihonor.hnstartupguide"', manifest)
        self.assertIn('hasCode(0x0101000c)=false', manifest)
        self.assertIn('isStatic(0x0101055a)=true', manifest)
        self.assertEqual(tree(self.conditional, guide.LAYOUT), tree(self.new, guide.LAYOUT))

    def test_expanded_button_order(self):
        layout = tree(self.conditional, guide.LAYOUT)
        bar = blocks(tree(self.orig, 'res/MN.xml'))
        self.assertEqual(bar['0x7f090233'][0], guide.TEXT)
        self.assertEqual(bar['0x7f0901f4'][0], guide.TEXT)
        self.assertLess(layout.index('id(0x010100d0)=@0x7f0901f4'), layout.index('layout=@0x7f0c0026'))
        self.assertEqual(next_type(self.conditional, guide.LAYOUT), 'com.hihonor.uikit.phone.hwbutton.widget.HwButton')
        self.assertEqual(blocks(layout)['0x7f0901ab'][0], guide.TEXT)

    def test_oversea_text_and_permission_groups(self):
        manifest = tree(self.tunnel, 'AndroidManifest.xml')
        for key, resource in [('involved', '004'), ('permissions', '005')]:
            self.assertRegex(manifest, rf'="user_experience_{key}_oversea"[^\n]+\n[^\n]+=@0x7f110{resource}')
        section = tree(self.tunnel, 'res/Nm.xml').split('E: content', 1)[1]
        self.assertEqual(re.findall(r'name=@(0x\w+)', section), ['0x7f0e0027', '0x7f0e0020', '0x7f0e0087'])
        self.assertEqual(section.count('line_feed=true'), 2)
        self.assertEqual(section.count('E: action'), 1)
        self.assertIn('com.hihonor.userexperience.USER_EXPERIENCE_PLAN', section)
        permissions = tree(self.tunnel, 'res/ki.xml')
        self.assertEqual(permissions.count('line_feed=true'), 6)
        self.assertEqual(re.findall(r'name=@0x7f0e00(\w+)', permissions), ['55','54','78','53','52','3c'])
        widgets = blocks(tree(self.orig, 'res/Ye.xml'))
        self.assertEqual(widgets['0x7f09009d'][0], 'com.hihonor.uikit.phone.hwswitch.widget.HwSwitch')
        self.assertEqual(widgets['0x7f09009e'][0], 'com.hihonor.hnstartupguide.view.AutofitTextView')
        self.assertEqual(widgets['0x7f090341'][0], guide.TEXT)
        resources = guide.tool('aapt2', 'dump', 'resources', self.tunnel)
        for rid in ('27','20','87','54','78','52','3c'):
            item = resources.split('resource 0x7f0e00' + rid + ' ', 1)[1].split('resource 0x', 1)[0]
            for locale in ('()', '(zh-rCN)'):
                text = next(line for line in item.splitlines() if line.strip().startswith(locale + ' '))
                self.assertNotIn('\\n', text)
                self.assertEqual(text.count('<a>'), int(rid == '20'))

    def test_unexpected_property_source_refused(self):
        with patch.object(guide, 'read', return_value=b'ro.product.locale.region=CN\n'):
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                us.check_inputs()

    def test_content_widgets_match_reference(self):
        ref = blocks(tree(self.orig, 'res/Pn.xml'))
        before = blocks(tree(self.orig, 'res/_Z.xml'))
        after = blocks(tree(self.new, guide.LAYOUT))
        ids = {'0x7f0900d1', '0x7f0900b7', '0x7f0900b5'}
        self.assertEqual(after.keys() - before.keys(), ids)
        for key in ids:
            self.assertEqual(after[key], ref[key])
            self.assertEqual(after[key][0], guide.TEXT)
        self.assertEqual(next_type(self.new, guide.LAYOUT), 'com.hihonor.uikit.phone.hwbutton.widget.HwButton')
        self.assertEqual(after['0x7f0901ab'], before['0x7f0901ab'])
        self.assertIn('layout=@0x7f0c0026', tree(self.new, guide.LAYOUT))

    def test_cn_body_is_still_incompatible(self):
        self.assertEqual(sha256(self.tunnel.read_bytes()).hexdigest(), guide.TUNNEL_SHA)
        cn = tree(self.tunnel, 'res/e_.xml')
        self.assertIn('name=@0x7f0e007d', cn)
        self.assertNotIn('line_feed=true', cn)
        self.assertEqual(tree(self.tunnel, 'res/Nm.xml').count('line_feed=true'), 2)
        data = guide.tool('aapt2', 'dump', 'resources', self.tunnel)
        item = data.split('resource 0x7f0e007d ', 1)[1].split('resource 0x', 1)[0]
        zh = next(line for line in item.splitlines() if '(zh-rCN)' in line)
        self.assertEqual(zh.count('<a>'), 3)
        self.assertNotIn('\\n', zh)
