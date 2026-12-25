"""r41 system 分区修复（375 DPI + 指纹屏下误判修复 + 默认主题 description.xml）的单元测试。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from stage_r40_system import (
    DEFAULT_ICONS_PATH,
    DEFAULT_THEME_DIR,
    LOCAL_PROP_PATH,
    REFRESH_RC_PATH,
    SYSTEM_LABEL,
    _add_tar_entry,
)
import stage_r41_system as rs


class StageR41SystemTests(unittest.TestCase):
    def test_patch_local_prop_r41_updates_density_and_fingerprint(self):
        sample = (
            b'ro.foo=1\n'
            b'msc.config.fp_type=8,1,0,0\n'
            b'ro.sf.lcd_density=380\n'
            b'ro.sf.real_lcd_density=380\n'
        )
        with patch.object(rs, 'R40_LOCAL_PROP_SHA256', sha256(sample).hexdigest()):
            patched = rs.patch_local_prop_r41(sample)
        self.assertEqual(
            patched,
            b'ro.foo=1\n'
            b'msc.config.fp_type=0,1,0,0\n'
            b'persist.sys.fingerprint.hardwareType=0\n'
            b'ro.sf.lcd_density=375\n'
            b'ro.sf.real_lcd_density=375\n',
        )

    def test_patch_local_prop_r41_rejects_duplicate_hardware_type(self):
        sample = (
            b'msc.config.fp_type=8,1,0,0\n'
            b'persist.sys.fingerprint.hardwareType=0\n'
            b'ro.sf.lcd_density=380\n'
            b'ro.sf.real_lcd_density=380\n'
        )
        with patch.object(rs, 'R40_LOCAL_PROP_SHA256', sha256(sample).hexdigest()):
            with self.assertRaises(ValueError):
                rs.patch_local_prop_r41(sample)

    def test_patch_local_prop_r41_rejects_hash_mismatch(self):
        with self.assertRaises(ValueError):
            rs.patch_local_prop_r41(b'msc.config.fp_type=8,1,0,0\n')

    def test_patch_refresh_rc_r41_validates_hash_and_adds_desc_seeding(self):
        sample = b'r40-rc-stub\n'
        with patch.object(rs, 'R40_REFRESH_RC_SHA256', sha256(sample).hexdigest()):
            patched = rs.patch_refresh_rc_r41(sample)
        self.assertIn(b'default_icons_seeded', patched)
        self.assertIn(b'default_theme_desc_seeded', patched)
        self.assertIn(b'/product_h/etc/default_theme/description.xml /data/themes/0/description.xml', patched)
        self.assertIn(b'property:persist.sys.usingtheme=', patched)
        with self.assertRaises(ValueError):
            rs.patch_refresh_rc_r41(b'wrong')

    def test_extract_default_theme_description_validates_hwtheme_xml(self):
        valid_xml = b'\xef\xbb\xbf<?xml version="1.0" encoding="UTF-8"?><HwTheme><title>Shadow</title><version>11.0.8</version></HwTheme>'
        buf = BytesIO()
        with ZipFile(buf, 'w') as zf:
            zf.writestr('description.xml', valid_xml)
        self.assertEqual(rs.extract_default_theme_description(buf.getvalue()), valid_xml)

        bad_buf = BytesIO()
        with ZipFile(bad_buf, 'w') as zf:
            zf.writestr('description.xml', b'<NotTheme/>')
        with self.assertRaises(ValueError):
            rs.extract_default_theme_description(bad_buf.getvalue())

    def test_stage_system_writes_description_with_selinux_xattr(self):
        lprop = (
            b'msc.config.fp_type=8,1,0,0\n'
            b'ro.sf.lcd_density=380\n'
            b'ro.sf.real_lcd_density=380\n'
        )
        rc = b'r40-rc\n'
        desc = b'<?xml version="1.0"?><HwTheme><title>T</title><version>1</version></HwTheme>'
        with TemporaryDirectory() as td:
            src = Path(td) / 'r40.tar'
            dst = Path(td) / 'r41.tar'
            with tarfile.open(src, 'w', format=tarfile.PAX_FORMAT) as arc:
                _add_tar_entry(arc, LOCAL_PROP_PATH, lprop, 0o644, 0)
                _add_tar_entry(arc, REFRESH_RC_PATH, rc, 0o644, 0)
                _add_tar_entry(arc, DEFAULT_THEME_DIR, None, 0o755, 0)
                _add_tar_entry(arc, DEFAULT_ICONS_PATH, b'icons', 0o644, 0)
            with (
                patch.object(rs, 'R40_LOCAL_PROP_SHA256', sha256(lprop).hexdigest()),
                patch.object(rs, 'R40_REFRESH_RC_SHA256', sha256(rc).hexdigest()),
            ):
                rs.stage_system(src, dst, desc)
            with tarfile.open(dst, 'r') as out:
                by_name = {m.name.removeprefix('./'): m for m in out}
                self.assertIn(rs.DEFAULT_DESC_PATH, by_name)
                m = by_name[rs.DEFAULT_DESC_PATH]
                self.assertEqual(m.mode, 0o644)
                self.assertEqual(m.uid, 0)
                self.assertEqual(m.gid, 0)
                self.assertEqual(m.pax_headers.get('SCHILY.xattr.security.selinux'), SYSTEM_LABEL)
                self.assertEqual(out.extractfile(m).read(), desc)

    def test_expected_hashes_are_real_sha256(self):
        for k, v in {**rs.EXPECTED_MODIFIED_SHA256, **rs.EXPECTED_ADDED_SHA256}.items():
            self.assertEqual(len(v), 64, f'Invalid digest for {k}: {v}')
            int(v, 16)


if __name__ == '__main__':
    unittest.main()
