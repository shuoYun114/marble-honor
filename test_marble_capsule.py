"""用 r59-connect 五分区及竖屏实测几何检查编译后的覆盖包。"""

from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from build_about_overlay import tool
import build_marble_glass as r59
import marble_capsule as candidate


TOP = 'status_bar_padding_top'
BOTTOM = 'status_bar_padding_bottom'
MARGIN = 'capsule_parent_margin_bottom'


def dimensions(dump):
    """读取 aapt2 输出的数值及限定符，避免将未命中的资源视为 0。"""
    result = {}
    for block in dump.split('    resource ')[1:]:
        name = block.split()[1]
        if name.startswith('dimen/'):
            for config, value, unit in re.findall(r'\(([^)]*)\) (-?[\d.]+)(dp|px)', block):
                result[name[6:], config] = float(value), unit
    return result


def pixels(value):
    size, unit = value
    return round(size * 459 / 160 if unit == 'dp' else size)


class InputTests(unittest.TestCase):
    def test_bad_r59_partition_cannot_publish(self):
        # 即使资源所在的 system 和 product 完好，也不能混入其他版本的分区。
        records = r59.base_records()
        for part in ('system', 'system_ext', 'product', 'vendor', 'odm'):
            def digest(path):
                if path.stem == part:
                    return '0' * 64
                return records[path.stem + '_a']['sha256']

            with self.subTest(part=part), TemporaryDirectory() as tmp, patch.object(r59, 'digest', digest):
                output = Path(tmp) / candidate.OUTPUT
                with self.assertRaisesRegex(ValueError, part):
                    candidate.build(output)
                self.assertFalse(output.exists())


class CapsuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.scratch = Path(temp.name)
        with patch.object(candidate, '_extract', wraps=candidate._extract) as extract:
            cls.apk = candidate.compile_candidate(cls.scratch)
            cls.inputs = {call.args[1]: call.args[0] for call in extract.call_args_list}
        cls.resources = tool('aapt2', 'dump', 'resources', cls.apk)
        cls.system = tool('aapt2', 'dump', 'resources', cls.scratch / 'SystemUI.apk')
        cls.oem = dimensions(tool('aapt2', 'dump', 'resources', cls.scratch / 'SystemUIResOverlay.apk'))

    def test_portrait_centers_and_heights(self):
        # 1080x2400@459，屏幕开孔安全区和 PhoneStatusBarView 高度均为 94。
        overlay = dimensions(self.resources)
        top = pixels(overlay.get((TOP, 'port-v36'), self.oem[TOP, '']))
        bottom = pixels(overlay.get((BOTTOM, 'port-v36'), self.oem[BOTTOM, 'port']))
        margin = pixels(overlay.get((MARGIN, 'port-v36'), dimensions(self.system)[MARGIN, '']))
        # HwNotchUtils.getExactlyNotchHeight 与图标可用高度共享这两项 padding。
        # DynamicUtils.getCapsuleHeight 再叠加大胶囊的上、下各 5dp。
        inset = pixels(dimensions(self.system)['capsule_padding_large', ''])
        self.assertGreaterEqual(bottom, inset)
        content_height = 94 - top - bottom
        capsule_height = content_height + 2 * inset
        capsule_bottom = 94 - margin
        centers = top + content_height / 2, capsule_bottom - capsule_height / 2
        self.assertEqual(centers, (49.5, 49.5))
        self.assertEqual((content_height, capsule_height), (43, 71))
        self.assertEqual((capsule_bottom - capsule_height, capsule_bottom), (14, 85))

    def test_packaged_baselines(self):
        self.assertEqual([pixels(self.oem[item]) for item in
                          [('status_bar_padding', ''), (TOP, ''), (BOTTOM, 'port')]], [72, 37, 14])
        for rid, name in [('7f071a2d', TOP), ('7f071a26', BOTTOM), ('7f070272', MARGIN)]:
            self.assertIn(f'resource 0x{rid} dimen/{name}\n', self.system)
        r42 = tool('aapt2', 'dump', 'resources', self.scratch / 'MarblePortSystemUIR42.apk')
        self.assertEqual(dimensions(r42), {(TOP, ''): (0, 'dp'), ('status_bar_padding_notch', ''): (16, 'dp')})
        self.assertIn('style/Widget.Magic.HnNumberButton.Transparent', r42)
        self.assertEqual(self.inputs[candidate.SYSUI_R42_PATH], r59.BASE / 'product.img')
        for entry in candidate.SYSTEM_PINS:
            self.assertEqual(self.inputs[entry], r59.BASE / 'system.img')

    def test_r59_panel_and_photo_coverage(self):
        # 面板给出的是居中开孔安全矩形，物理孔上沿以照片相对差估计。
        panel = tool('aapt2', 'dump', 'resources', self.scratch / 'MarblePanelOverlay.apk')
        for config in ('', '420dpi', '560dpi'):
            self.assertEqual(dimensions(panel)['status_bar_height_portrait', config], (94, 'px'))
            self.assertIn(f'({config}) "M 0,0 H -28 V 94 H 28 V 0 H 0 Z"', panel)
        status = dimensions(self.system)
        inset = pixels(status['capsule_padding_large', ''])
        old_top = pixels(self.oem[TOP, '']) - inset
        self.assertEqual((old_top, pixels(status[MARGIN, ''])), (23, 0))
        overlay = dimensions(self.resources)
        new_top = pixels(overlay[TOP, 'port-v36']) - inset
        self.assertEqual(old_top - new_top, pixels(overlay[MARGIN, 'port-v36']))
        for gap in (3, 4, 5):
            self.assertLess(new_top, old_top - gap)

    def test_only_three_portrait_dimensions(self):
        self.assertEqual(dimensions(self.resources), {
            (TOP, 'port-v36'): (28, 'px'), (BOTTOM, 'port-v36'): (23, 'px'),
            (MARGIN, 'port-v36'): (9, 'px'),
        })
        self.assertEqual(self.resources.count('    resource '), 3)
        with ZipFile(self.apk) as archive:
            self.assertCountEqual(archive.namelist(), ['AndroidManifest.xml', 'resources.arsc'])
        manifest = tool('aapt2', 'dump', 'xmltree', self.apk, '--file', 'AndroidManifest.xml')
        self.assertIn('package="local.marble.port.systemui.position"', manifest)
        for name, value in [('targetPackage', '"com.android.systemui"'), ('priority', '570'),
                            ('isStatic', 'true'), ('hasCode', 'false')]:
            self.assertRegex(manifest, rf':{name}\(0x[\da-f]+\)={re.escape(value)}(?:\s|$)')

    def test_only_verified_product_payload(self):
        self.assertEqual(candidate.TARGET, 'overlay/MarblePortCapsulePosition.apk')
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            unsigned = root / candidate.OUTPUT
            unsigned.write_bytes(self.apk.read_bytes())
            signed = root / 'signed' / Path(candidate.TARGET).name
            signed.parent.mkdir()
            with self.assertRaises(FileNotFoundError):
                candidate.signed_payloads(root)
            signed.write_bytes(unsigned.read_bytes())
            with self.assertRaises(subprocess.CalledProcessError):
                candidate.signed_payloads(root)
            # 已签名的 r42 也不能替代本次的候选包。
            signed.write_bytes((self.scratch / 'MarblePortSystemUIR42.apk').read_bytes())
            with self.assertRaises(ValueError):
                candidate.signed_payloads(root)
            unsigned.write_bytes(signed.read_bytes())
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                candidate.signed_payloads(root)

    def test_existing_destination_rejected(self):
        with self.assertRaises(FileExistsError):
            candidate.build(self.apk)
        broken = self.scratch / 'dangling.apk'
        broken.symlink_to('absent')
        with self.assertRaises(FileExistsError):
            candidate.build(broken)
        self.assertFalse((self.scratch / 'absent').exists())


if __name__ == '__main__':
    unittest.main()
