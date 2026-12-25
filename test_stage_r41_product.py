"""r41 product 分区修复（375 DPI + About R41 静态 RRO）的单元测试。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from prepare_dsu_r7_product import PANEL_PATHS
from stage_r33_agp_default import PROP_PATH
import stage_r41_product as rp


class StageR41ProductTests(unittest.TestCase):
    def test_patch_prop_375_updates_density_only(self):
        fake_prop = b'ro.product.name=marble\nro.sf.lcd_density=380\nro.foo=bar\n'
        fake_sha = sha256(fake_prop).hexdigest()
        with patch.dict(rp.R38_PAYLOAD_SHA256, {PROP_PATH: fake_sha}):
            patched = rp.patch_prop_375(fake_prop)
        self.assertEqual(patched, b'ro.product.name=marble\nro.sf.lcd_density=375\nro.foo=bar\n')

    def test_patch_prop_375_rejects_hash_mismatch(self):
        with self.assertRaises(ValueError):
            rp.patch_prop_375(b'ro.sf.lcd_density=380\n')

    def test_patch_prop_375_rejects_wrong_density(self):
        bad = b'ro.sf.lcd_density=392\n'
        with patch.dict(rp.R38_PAYLOAD_SHA256, {PROP_PATH: sha256(bad).hexdigest()}):
            with self.assertRaises(ValueError):
                rp.patch_prop_375(bad)

    def test_patch_panel_375_updates_1080x2400_row_only(self):
        path = next(iter(PANEL_PATHS))
        xml = (
            b'<?xml version="1.0" encoding="utf-8"?>\n'
            b'<displayConfiguration><densityMapping>'
            b'<density><width>720</width><height>1600</height><density>380</density></density>'
            b'<density><width>1080</width><height>2400</height><density>380</density></density>'
            b'</densityMapping></displayConfiguration>\n'
        )
        with patch.dict(rp.R38_PAYLOAD_SHA256, {path: sha256(xml).hexdigest()}):
            patched = rp.patch_panel_375(path, xml)
        self.assertIn(b'<width>720</width><height>1600</height><density>380</density>', patched)
        self.assertIn(b'<width>1080</width><height>2400</height><density>375</density>', patched)

    def test_patch_panel_375_rejects_malformed_xml(self):
        path = next(iter(PANEL_PATHS))
        bad = b'<displayConfiguration><broken'
        with patch.dict(rp.R38_PAYLOAD_SHA256, {path: sha256(bad).hexdigest()}):
            with self.assertRaises(ValueError):
                rp.patch_panel_375(path, bad)

    def test_expected_hashes_are_real_sha256(self):
        for k, v in {**rp.EXPECTED_MODIFIED_SHA256, **rp.EXPECTED_ADDED_SHA256}.items():
            self.assertEqual(len(v), 64, f'Invalid digest for {k}: {v}')
            int(v, 16)


if __name__ == '__main__':
    unittest.main()
