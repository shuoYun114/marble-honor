"""r43 product 分区修复（About R43 静态 RRO）的单元测试。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from prepare_dsu_r7_product import PANEL_PATHS, add
from stage_r33_agp_default import PROP_PATH
import stage_r43_product as rp


class StageR43ProductTests(unittest.TestCase):
    def test_expected_hashes_are_real_sha256(self):
        self.assertEqual(set(rp.EXPECTED_ADDED_SHA256), {rp.ABOUT_R43_PATH})
        for path, digest in rp.EXPECTED_ADDED_SHA256.items():
            self.assertEqual(len(digest), 64, f'Invalid digest for {path}: {digest}')
            int(digest, 16)

    def test_stage_product_adds_all_five_overlays_with_selinux_xattr(self):
        payloads = {
            'r38/icon-mask/MarblePortIconMask.apk': b'icon',
            'r41/about/MarblePortAboutR41.apk': b'a41',
            'r42/about/MarblePortAboutR42.apk': b'a42',
            'r42/systemui/MarblePortSystemUIR42.apk': b's42',
            'r43/about/MarblePortAboutR43.apk': b'a43',
        }
        with TemporaryDirectory() as td:
            work = Path(td)
            for rel, data in payloads.items():
                p = work / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)

            r29_tar = work / 'r29/product.tar'
            r29_tar.parent.mkdir(parents=True, exist_ok=True)
            with tarfile.open(r29_tar, 'w', format=tarfile.PAX_FORMAT) as arc:
                add(arc, PROP_PATH, BytesIO(b'p'), 1)
                for p in PANEL_PATHS:
                    add(arc, p, BytesIO(b'x'), 1)

            dst = work / 'out.tar'
            fake_r38 = {PROP_PATH: lambda b: b, **{p: (lambda b: b) for p in PANEL_PATHS}}
            with (
                patch.object(rp, 'WORK', work),
                patch.object(rp, 'ICON_SHA256', sha256(b'icon').hexdigest()),
                patch.object(rp, 'ABOUT_R41_SHA256', sha256(b'a41').hexdigest()),
                patch.object(rp, 'ABOUT_R42_SHA256', sha256(b'a42').hexdigest()),
                patch.object(rp, 'SYSUI_R42_SHA256', sha256(b's42').hexdigest()),
                patch.object(rp, 'ABOUT_R43_SHA256', sha256(b'a43').hexdigest()),
                patch.object(rp, 'patch_r33_prop', side_effect=lambda b: b),
                patch.object(rp, 'R38_TRANSFORMS', fake_r38),
                patch.object(rp, 'patch_prop_375', side_effect=lambda b: b),
                patch.object(rp, 'patch_panel_375', side_effect=lambda p, b: b),
            ):
                rp.stage_product(dst)

            with tarfile.open(dst, 'r') as arc:
                by_name = {m.name.removeprefix('./'): m for m in arc}
                self.assertIn(rp.ABOUT_R43_PATH, by_name)
                m = by_name[rp.ABOUT_R43_PATH]
                self.assertEqual((m.mode, m.uid, m.gid), (0o644, 0, 0))
                self.assertEqual(m.pax_headers.get('SCHILY.xattr.security.selinux'), 'u:object_r:system_file:s0')
                self.assertEqual(arc.extractfile(m).read(), b'a43')

    def test_stage_product_rejects_bad_about_r43_pin(self):
        with TemporaryDirectory() as td:
            work = Path(td)
            for rel, data in (
                ('r38/icon-mask/MarblePortIconMask.apk', b'i'),
                ('r41/about/MarblePortAboutR41.apk', b'a41'),
                ('r42/about/MarblePortAboutR42.apk', b'a42'),
                ('r42/systemui/MarblePortSystemUIR42.apk', b's42'),
                ('r43/about/MarblePortAboutR43.apk', b'tampered'),
            ):
                p = work / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
            with (
                patch.object(rp, 'WORK', work),
                patch.object(rp, 'ICON_SHA256', sha256(b'i').hexdigest()),
                patch.object(rp, 'ABOUT_R41_SHA256', sha256(b'a41').hexdigest()),
                patch.object(rp, 'ABOUT_R42_SHA256', sha256(b'a42').hexdigest()),
                patch.object(rp, 'SYSUI_R42_SHA256', sha256(b's42').hexdigest()),
                patch.object(rp, 'ABOUT_R43_SHA256', sha256(b'expected').hexdigest()),
            ):
                with self.assertRaises(ValueError):
                    rp.stage_product(work / 'out.tar')


if __name__ == '__main__':
    unittest.main()
