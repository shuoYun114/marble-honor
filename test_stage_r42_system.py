"""r42 system 分区修复（挖孔参数校准 + 禁用 LHDC 软编 + 关闭锁屏透明模式）的单元测试。"""

from hashlib import sha256
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from stage_r40_system import LOCAL_PROP_PATH, SYSTEM_LABEL, _add_tar_entry
import stage_r42_system as rs


class StageR42SystemTests(unittest.TestCase):
    def test_patch_local_prop_r42_updates_notch_bt_and_keyguard_transparent(self):
        sample = (
            b'ro.foo=1\n'
            b'msc.config.notch_size=74,135,599,46\n'
            b'ro.bar=2\n'
            b'ro.config.bt_a2dp_disabled_enc=6,9\n'
        )
        with patch.object(rs, 'R41_LOCAL_PROP_SHA256', sha256(sample).hexdigest()):
            patched = rs.patch_local_prop_r42(sample)
        self.assertEqual(
            patched,
            b'ro.foo=1\n'
            b'msc.config.notch_size=56,94,512,28\n'
            b'ro.config.sysui.keyguard_support_transparent_mode=0\n'
            b'ro.bar=2\n'
            b'ro.config.bt_a2dp_disabled_enc=6,9,11,12\n',
        )

    def test_patch_local_prop_r42_rejects_hash_mismatch(self):
        with self.assertRaises(ValueError):
            rs.patch_local_prop_r42(
                b'msc.config.notch_size=74,135,599,46\nro.config.bt_a2dp_disabled_enc=6,9\n'
            )

    def test_patch_local_prop_r42_rejects_preexisting_transparent_key(self):
        sample = (
            b'msc.config.notch_size=74,135,599,46\n'
            b'ro.config.sysui.keyguard_support_transparent_mode=1\n'
            b'ro.config.bt_a2dp_disabled_enc=6,9\n'
        )
        with patch.object(rs, 'R41_LOCAL_PROP_SHA256', sha256(sample).hexdigest()):
            with self.assertRaises(ValueError):
                rs.patch_local_prop_r42(sample)

    def test_patch_local_prop_r42_rejects_unexpected_old_value(self):
        sample = (
            b'msc.config.notch_size=56,94,512,28\n'
            b'ro.config.bt_a2dp_disabled_enc=6,9\n'
        )
        with patch.object(rs, 'R41_LOCAL_PROP_SHA256', sha256(sample).hexdigest()):
            with self.assertRaises(ValueError):
                rs.patch_local_prop_r42(sample)

    def test_patch_local_prop_r42_rejects_missing_or_duplicate_key(self):
        missing = b'msc.config.notch_size=74,135,599,46\n'
        with patch.object(rs, 'R41_LOCAL_PROP_SHA256', sha256(missing).hexdigest()):
            with self.assertRaises(ValueError):
                rs.patch_local_prop_r42(missing)

        dup = (
            b'msc.config.notch_size=74,135,599,46\n'
            b'msc.config.notch_size=74,135,599,46\n'
            b'ro.config.bt_a2dp_disabled_enc=6,9\n'
        )
        with patch.object(rs, 'R41_LOCAL_PROP_SHA256', sha256(dup).hexdigest()):
            with self.assertRaises(ValueError):
                rs.patch_local_prop_r42(dup)

    def test_stage_system_replaces_local_prop_preserving_metadata(self):
        lprop = (
            b'msc.config.notch_size=74,135,599,46\n'
            b'ro.config.bt_a2dp_disabled_enc=6,9\n'
        )
        with TemporaryDirectory() as td:
            src = Path(td) / 'r41.tar'
            dst = Path(td) / 'r42.tar'
            with tarfile.open(src, 'w', format=tarfile.PAX_FORMAT) as arc:
                _add_tar_entry(arc, LOCAL_PROP_PATH, lprop, 0o644, 0)
            with patch.object(rs, 'R41_LOCAL_PROP_SHA256', sha256(lprop).hexdigest()):
                rs.stage_system(src, dst)
            with tarfile.open(dst, 'r') as out:
                members = list(out)
                self.assertEqual(len(members), 1)
                m = members[0]
                self.assertEqual(m.name.removeprefix('./'), LOCAL_PROP_PATH)
                self.assertEqual((m.mode, m.uid, m.gid), (0o644, 0, 0))
                self.assertEqual(m.pax_headers.get('SCHILY.xattr.security.selinux'), SYSTEM_LABEL)
                content = out.extractfile(m).read()
                self.assertIn(b'msc.config.notch_size=56,94,512,28\n', content)
                self.assertIn(b'ro.config.sysui.keyguard_support_transparent_mode=0\n', content)
                self.assertIn(b'ro.config.bt_a2dp_disabled_enc=6,9,11,12\n', content)

    def test_expected_hashes_are_real_sha256(self):
        for path, digest in rs.EXPECTED_MODIFIED_SHA256.items():
            self.assertEqual(len(digest), 64, f'Invalid digest for {path}: {digest}')
            int(digest, 16)


if __name__ == '__main__':
    unittest.main()
