"""r42 product 分区修复（About R42 + SystemUI R42 静态覆盖包）的单元测试。"""

from hashlib import sha256
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from prepare_dsu_r7_product import PANEL_PATHS, add
from stage_r33_agp_default import PROP_PATH
import stage_r42_product as rp


class StageR42ProductTests(unittest.TestCase):
    def test_expected_hashes_are_real_sha256(self):
        self.assertEqual(
            set(rp.EXPECTED_ADDED_SHA256),
            {rp.ABOUT_R42_PATH, rp.SYSUI_R42_PATH},
        )
        for path, digest in rp.EXPECTED_ADDED_SHA256.items():
            self.assertEqual(len(digest), 64, f'Invalid digest for {path}: {digest}')
            int(digest, 16)

    def test_stage_product_adds_all_four_overlays_with_selinux_xattr(self):
        icon = b'fake-icon-apk'
        about41 = b'fake-about-r41-apk'
        about42 = b'fake-about-r42-apk'
        sysui42 = b'fake-sysui-r42-apk'
        prop_r29 = b'r29-prop\n'
        panel_r29 = b'r29-panel\n'

        with TemporaryDirectory() as td:
            work = Path(td)
            for rel, data in (
                ('r38/icon-mask/MarblePortIconMask.apk', icon),
                ('r41/about/MarblePortAboutR41.apk', about41),
                ('r42/about/MarblePortAboutR42.apk', about42),
                ('r42/systemui/MarblePortSystemUIR42.apk', sysui42),
            ):
                target = work / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)

            r29_tar = work / 'r29/product.tar'
            r29_tar.parent.mkdir(parents=True, exist_ok=True)
            with tarfile.open(r29_tar, 'w', format=tarfile.PAX_FORMAT) as arc:
                from io import BytesIO
                add(arc, PROP_PATH, BytesIO(prop_r29), len(prop_r29))
                for p in PANEL_PATHS:
                    add(arc, p, BytesIO(panel_r29), len(panel_r29))

            dst = work / 'out.tar'
            fake_r38_transforms = {
                PROP_PATH: lambda b: b + b'r38\n',
                **{p: (lambda b: b + b'r38\n') for p in PANEL_PATHS},
            }
            with (
                patch.object(rp, 'WORK', work),
                patch.object(rp, 'ICON_SHA256', sha256(icon).hexdigest()),
                patch.object(rp, 'ABOUT_R41_SHA256', sha256(about41).hexdigest()),
                patch.object(rp, 'ABOUT_R42_SHA256', sha256(about42).hexdigest()),
                patch.object(rp, 'SYSUI_R42_SHA256', sha256(sysui42).hexdigest()),
                patch.object(rp, 'patch_r33_prop', side_effect=lambda b: b + b'r33\n'),
                patch.object(rp, 'R38_TRANSFORMS', fake_r38_transforms),
                patch.object(rp, 'patch_prop_375', side_effect=lambda b: b + b'r41\n'),
                patch.object(rp, 'patch_panel_375', side_effect=lambda p, b: b + b'r41\n'),
            ):
                rp.stage_product(dst)

            with tarfile.open(dst, 'r') as arc:
                by_name = {m.name.removeprefix('./'): m for m in arc}
                for path, payload in (
                    (rp.ICON_PATH, icon),
                    (rp.ABOUT_R41_PATH, about41),
                    (rp.ABOUT_R42_PATH, about42),
                    (rp.SYSUI_R42_PATH, sysui42),
                ):
                    self.assertIn(path, by_name)
                    m = by_name[path]
                    self.assertEqual((m.mode, m.uid, m.gid), (0o644, 0, 0))
                    self.assertEqual(
                        m.pax_headers.get('SCHILY.xattr.security.selinux'),
                        'u:object_r:system_file:s0',
                    )
                    self.assertEqual(arc.extractfile(m).read(), payload)

    def test_stage_product_rejects_bad_sysui_pin(self):
        with TemporaryDirectory() as td:
            work = Path(td)
            for rel, data in (
                ('r38/icon-mask/MarblePortIconMask.apk', b'i'),
                ('r41/about/MarblePortAboutR41.apk', b'a41'),
                ('r42/about/MarblePortAboutR42.apk', b'a42'),
                ('r42/systemui/MarblePortSystemUIR42.apk', b'tampered'),
            ):
                target = work / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            with (
                patch.object(rp, 'WORK', work),
                patch.object(rp, 'ICON_SHA256', sha256(b'i').hexdigest()),
                patch.object(rp, 'ABOUT_R41_SHA256', sha256(b'a41').hexdigest()),
                patch.object(rp, 'ABOUT_R42_SHA256', sha256(b'a42').hexdigest()),
                patch.object(rp, 'SYSUI_R42_SHA256', sha256(b'expected').hexdigest()),
            ):
                with self.assertRaises(ValueError):
                    rp.stage_product(work / 'out.tar')

    def test_stage_product_rejects_preexisting_overlay_conflict(self):
        icon = b'i'
        about41 = b'a41'
        about42 = b'a42'
        sysui42 = b's42'
        with TemporaryDirectory() as td:
            work = Path(td)
            for rel, data in (
                ('r38/icon-mask/MarblePortIconMask.apk', icon),
                ('r41/about/MarblePortAboutR41.apk', about41),
                ('r42/about/MarblePortAboutR42.apk', about42),
                ('r42/systemui/MarblePortSystemUIR42.apk', sysui42),
            ):
                target = work / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)

            r29_tar = work / 'r29/product.tar'
            r29_tar.parent.mkdir(parents=True, exist_ok=True)
            with tarfile.open(r29_tar, 'w', format=tarfile.PAX_FORMAT) as arc:
                from io import BytesIO
                add(arc, PROP_PATH, BytesIO(b'p'), 1)
                for p in PANEL_PATHS:
                    add(arc, p, BytesIO(b'x'), 1)
                add(arc, rp.SYSUI_R42_PATH, BytesIO(b'dup'), 3)

            fake_r38_transforms = {
                PROP_PATH: lambda b: b,
                **{p: (lambda b: b) for p in PANEL_PATHS},
            }
            with (
                patch.object(rp, 'WORK', work),
                patch.object(rp, 'ICON_SHA256', sha256(icon).hexdigest()),
                patch.object(rp, 'ABOUT_R41_SHA256', sha256(about41).hexdigest()),
                patch.object(rp, 'ABOUT_R42_SHA256', sha256(about42).hexdigest()),
                patch.object(rp, 'SYSUI_R42_SHA256', sha256(sysui42).hexdigest()),
                patch.object(rp, 'patch_r33_prop', side_effect=lambda b: b),
                patch.object(rp, 'R38_TRANSFORMS', fake_r38_transforms),
                patch.object(rp, 'patch_prop_375', side_effect=lambda b: b),
                patch.object(rp, 'patch_panel_375', side_effect=lambda p, b: b),
            ):
                with self.assertRaises(ValueError):
                    rp.stage_product(work / 'out.tar')


if __name__ == '__main__':
    unittest.main()
