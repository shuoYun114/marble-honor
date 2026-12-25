"""对照 r46 实际布局，确保开机向导的下一步控件符合原代码的类型转换。"""
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from build_about_overlay import tool
from prepare_dsu_r18 import WORK
import build_r47_guide as guide


def next_type(apk, path):
    xml = tool('aapt2', 'dump', 'xmltree', apk, '--file', path)
    nodes = re.split(r'\n\s*E: ', xml)
    matches = [node.split()[0] for node in nodes if 'id(0x010100d0)=@0x7f0901f4' in node]
    tag, = matches
    return tag


@unittest.skipUnless((WORK / 'r46-compat-trial/system.img').is_file() and shutil.which('aapt2')
                     and shutil.which('dump.erofs'), '需 r46 系统镜像及资源工具')
class GuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cls.old = root / 'guide.apk'
        cls.old.write_bytes(subprocess.check_output(['dump.erofs', '--cat', '--path=/' + guide.GUIDE,
                                                      WORK / 'r46-compat-trial/system.img']))
        cls.new = guide.build(root / 'candidate')

    def test_next_button_type(self):
        required = 'com.hihonor.uikit.phone.hwbutton.widget.HwButton'
        self.assertEqual(next_type(self.old, 'res/Pn.xml'), required)
        self.assertEqual(next_type(self.new, guide.LAYOUT), required)

    def test_only_tag_changed(self):
        def tree(apk, path):
            xml = tool('aapt2', 'dump', 'xmltree', apk, '--file', path)
            return re.sub(r' \(line=\d+\)', '', xml)
        old = tree(self.old, 'res/_Z.xml')
        self.assertEqual(old.count('com.hihonor.hnstartupguide.view.AutofitTextView'), 1)
        self.assertEqual(tree(self.new, guide.LAYOUT), old.replace(
            'com.hihonor.hnstartupguide.view.AutofitTextView', 'com.hihonor.uikit.phone.hwbutton.widget.HwButton'))
        self.assertIn('id(0x010100d0)=@0x7f0901ab', old)
        self.assertIn('layout=@0x7f0c0026', old)

    def test_single_layout(self):
        resources = tool('aapt2', 'dump', 'resources', self.new)
        self.assertEqual(re.findall(r'resource 0x\w+ (\S+)', resources), ['layout/page_user_improvement_abroad'])
        manifest = tool('aapt2', 'dump', 'xmltree', self.new, '--file', 'AndroidManifest.xml')
        self.assertIn('targetPackage(0x01010021)="com.hihonor.hnstartupguide"', manifest)
        self.assertIn('hasCode(0x0101000c)=false', manifest)
        self.assertIn('priority(0x0101001c)=570', manifest)
