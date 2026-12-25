"""覆盖 r45 产品分区的密度变换、哈希锁定和归档重放。"""

from hashlib import sha256
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import stage_r45_product as rp


class StageR45ProductTest(unittest.TestCase):
    def test_expected_hashes_match_release_pins(self):
        self.assertEqual(set(rp.PANEL_R44_SHA256), set(rp.PANEL_PATHS))
        self.assertEqual(set(rp.PANEL_R45_SHA256), set(rp.PANEL_PATHS))
        self.assertEqual(
            rp.EXPECTED_MODIFIED_SHA256,
            {
                'etc/build.prop': '050413d5ff994921d685c70619b77ab5c320cdc2f005ab5e3459072e07eedc57',
                'etc/displayconfig/display_id_4630946370515662721.xml': 'c079ed773bebd979b342ba083ee1f01447eb31d24dc48a7b36736abbf162d23b',
                'etc/displayconfig/display_id_4630946480857061761.xml': 'e6f49748b83d4ad6f4e0d461e8a1c5b6ff5e2582fc306dfad6bfbb84849a8c4b',
            },
        )
        self.assertEqual(rp.ABOUT_R45_PATH, 'overlay/MarblePortAboutR45.apk')
        self.assertEqual(rp.ABOUT_R45_SHA256, 'ba79206615ded4afdad220e3ce89c8f250118084e682f0afd534932ee0266106')
        self.assertEqual(rp.EXPECTED_ADDED_SHA256, {rp.ABOUT_R45_PATH: rp.ABOUT_R45_SHA256})

    def test_patch_prop_changes_only_density(self):
        before = b'ro.product.name=marble\nro.sf.lcd_density=375\nro.other=375\n'
        after = b'ro.product.name=marble\nro.sf.lcd_density=459\nro.other=375\n'
        with (
            patch.object(rp, 'PROP_R44_SHA256', sha256(before).hexdigest()),
            patch.object(rp, 'PROP_R45_SHA256', sha256(after).hexdigest()),
        ):
            self.assertEqual(rp.patch_prop_459(before), after)

    def test_patch_prop_rejects_wrong_input_hash(self):
        with self.assertRaisesRegex(ValueError, r'r44 product etc/build\.prop SHA-256'):
            rp.patch_prop_459(b'ro.sf.lcd_density=375\n')

    def test_patch_prop_requires_one_exact_assignment(self):
        for content in (
            b'ro.sf.lcd_density=459\n',
            b'ro.sf.lcd_density=375',
            b'ro.sf.lcd_density=375\n' * 2,
        ):
            with self.subTest(content=content), patch.object(rp, 'PROP_R44_SHA256', sha256(content).hexdigest()):
                with self.assertRaisesRegex(ValueError, 'exactly one'):
                    rp.patch_prop_459(content)

    def test_patch_prop_rejects_wrong_output_hash(self):
        before = b'ro.sf.lcd_density=375\n'
        with patch.object(rp, 'PROP_R44_SHA256', sha256(before).hexdigest()):
            with self.assertRaisesRegex(ValueError, r'r45 product etc/build\.prop SHA-256'):
                rp.patch_prop_459(before)

    def test_patch_panel_changes_only_density_for_each_path(self):
        before = b'<?xml version="1.0"?>\n<panel><density>375</density><other>375</other></panel>\n'
        after = b'<?xml version="1.0"?>\n<panel><density>459</density><other>375</other></panel>\n'
        for path in rp.PANEL_PATHS:
            with (
                self.subTest(path=path),
                patch.dict(rp.PANEL_R44_SHA256, {path: sha256(before).hexdigest()}),
                patch.dict(rp.PANEL_R45_SHA256, {path: sha256(after).hexdigest()}),
            ):
                self.assertEqual(rp.patch_panel_459(path, before), after)

    def test_patch_panel_rejects_unknown_path(self):
        with self.assertRaisesRegex(ValueError, 'Unknown r44 panel path'):
            rp.patch_panel_459('etc/displayconfig/unknown.xml', b'<density>375</density>')

    def test_patch_panel_rejects_wrong_input_hash(self):
        for path in rp.PANEL_PATHS:
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'r44 product .* SHA-256'):
                rp.patch_panel_459(path, b'<density>375</density>')

    def test_patch_panel_requires_one_density_element(self):
        path = next(iter(rp.PANEL_PATHS))
        for content in (
            b'<panel><density>459</density></panel>',
            b'<panel><density>375</density><density>375</density></panel>',
        ):
            with self.subTest(content=content), patch.dict(rp.PANEL_R44_SHA256, {path: sha256(content).hexdigest()}):
                with self.assertRaisesRegex(ValueError, 'exactly one'):
                    rp.patch_panel_459(path, content)

    def test_patch_panel_rejects_malformed_xml_even_with_both_hashes_matching(self):
        path = next(iter(rp.PANEL_PATHS))
        before = b'<panel><density>375</density>'
        after = b'<panel><density>459</density>'
        with (
            patch.dict(rp.PANEL_R44_SHA256, {path: sha256(before).hexdigest()}),
            patch.dict(rp.PANEL_R45_SHA256, {path: sha256(after).hexdigest()}),
        ):
            with self.assertRaisesRegex(ValueError, 'Malformed panel XML'):
                rp.patch_panel_459(path, before)

    def test_patch_panel_rejects_wrong_output_hash(self):
        path = next(iter(rp.PANEL_PATHS))
        before = b'<panel><density>375</density></panel>'
        with patch.dict(rp.PANEL_R44_SHA256, {path: sha256(before).hexdigest()}):
            with self.assertRaisesRegex(ValueError, 'r45 product .* SHA-256'):
                rp.patch_panel_459(path, before)

    def test_stage_product_replays_real_r29_tar_and_appends_all_overlays(self):
        overlays = {
            rp.ICON_PATH: rp.ICON_SHA256,
            rp.ABOUT_R41_PATH: rp.ABOUT_R41_SHA256,
            rp.ABOUT_R42_PATH: rp.ABOUT_R42_SHA256,
            rp.SYSUI_R42_PATH: rp.SYSUI_R42_SHA256,
            rp.ABOUT_R43_PATH: rp.ABOUT_R43_SHA256,
            rp.ABOUT_R44_PATH: rp.ABOUT_R44_SHA256,
            **rp.EXPECTED_ADDED_SHA256,
        }
        with TemporaryDirectory() as tmp:
            destination = Path(tmp) / 'product.tar'
            destination.write_bytes(b'previous product')
            rp.stage_product(destination)
            with tarfile.open(rp.WORK / 'r29/product.tar') as source:
                source_names = source.getnames()
            with tarfile.open(destination) as product:
                self.assertEqual(product.getnames(), source_names + [f'./{name}' for name in overlays])
                entries = {item.name.removeprefix('./'): item for item in product}
                for name, digest in {**rp.EXPECTED_MODIFIED_SHA256, **overlays}.items():
                    with self.subTest(name=name):
                        entry = entries[name]
                        self.assertTrue(entry.isfile())
                        with product.extractfile(entry) as stream:
                            self.assertEqual(sha256(stream.read()).hexdigest(), digest)
                        if name in overlays:
                            self.assertEqual(entry.mode, 0o644)
                            self.assertEqual(entry.pax_headers['SCHILY.xattr.security.selinux'], 'u:object_r:system_file:s0')

    def test_stage_product_rejects_wrong_r45_apk_pin(self):
        with TemporaryDirectory() as tmp, patch.object(rp, 'ABOUT_R45_SHA256', '0' * 64):
            destination = Path(tmp) / 'product.tar'
            with self.assertRaisesRegex(ValueError, 'r45 about overlay APK SHA-256'):
                rp.stage_product(destination)
            self.assertFalse(destination.exists())

    def test_stage_product_preserves_destination_if_overlay_append_fails(self):
        with TemporaryDirectory() as tmp, patch.object(rp, 'add', side_effect=OSError('append failed')):
            destination = Path(tmp) / 'product.tar'
            destination.write_bytes(b'previous product')
            with self.assertRaisesRegex(OSError, 'append failed'):
                rp.stage_product(destination)
            self.assertEqual(destination.read_bytes(), b'previous product')
            self.assertEqual(list(Path(tmp).iterdir()), [destination])


if __name__ == '__main__':
    unittest.main()
