"""Check the exact 380 DPI product edits applied by r38."""

from hashlib import sha256
from pathlib import Path
import tarfile
import unittest
from unittest.mock import patch

from prepare_dsu_r7_product import PANEL_PATHS
import stage_r33_agp_default as r33
import stage_r38_density as stage

_PROP_LINE = b'ro.sf.lcd_density=392'
_AGP_LINE = b'msc.agp.screen_default_freq=2\n'
_OLD_DENSITY = b'<density>392</density>'
_NEW_DENSITY = b'<density>380</density>'
_ROW = b'<density><width>1080</width><height>2400</height>' + _OLD_DENSITY + b'</density>'


def panel(rows):
    return b'<displayConfiguration><densityMapping>' + rows + b'</densityMapping></displayConfiguration>'


class DensityTest(unittest.TestCase):
    def test_transform_paths(self):
        self.assertEqual(set(stage.TRANSFORMS), {'etc/build.prop', *PANEL_PATHS})
        self.assertTrue(all(callable(transform) for transform in stage.TRANSFORMS.values()))

    def test_prop_changes_only_the_exact_assignment(self):
        prefix = b'# ro.sf.lcd_density=392\r\nro.sf.lcd_density.other=392\r\nother=\xff\r\n'
        suffix = b'\r\n' + _AGP_LINE
        source = prefix + _PROP_LINE + suffix
        with patch.object(stage, 'PROP_SHA256', sha256(source).hexdigest()):
            self.assertEqual(stage.TRANSFORMS[r33.PROP_PATH](source),
                             prefix + b'ro.sf.lcd_density=380' + suffix)

    def test_prop_requires_r33_output_hash(self):
        self.assertEqual(stage.PROP_SHA256, r33.PROP_PATCHED_SHA256)
        with self.assertRaisesRegex(ValueError, 'r37 product .* SHA-256'):
            stage.TRANSFORMS[r33.PROP_PATH](_PROP_LINE + b'\n' + _AGP_LINE)

    def test_prop_rejects_missing_duplicate_or_wrong_assignment(self):
        for source in (b'# ' + _PROP_LINE, _PROP_LINE + b'\nro.sf.lcd_density\t=380',
                       b'ro.sf.lcd_density=380'):
            with self.subTest(source=source), patch.object(stage, 'PROP_SHA256', sha256(source).hexdigest()):
                with self.assertRaisesRegex(ValueError, 'exactly one ro.sf.lcd_density=392 assignment'):
                    stage.TRANSFORMS[r33.PROP_PATH](source)

    def test_panels_change_only_the_matching_resolution(self):
        # A comment contains an identical row, and another resolution also uses 392 DPI.
        prefix = b'<!-- \xe5\xb1\x8f\xe5\xb9\x95 ' + _ROW + b' -->\r\n'
        suffix = b'\r\n' + _ROW.replace(b'1080', b'1440')
        source = b'\xef\xbb\xbf' + panel(prefix + _ROW + suffix)
        expected = b'\xef\xbb\xbf' + panel(prefix + _ROW.replace(_OLD_DENSITY, _NEW_DENSITY) + suffix)
        for path in PANEL_PATHS:
            with self.subTest(path=path):
                self.assertEqual(stage.TRANSFORMS[path](source), expected)

    def test_panels_reject_invalid_mappings(self):
        cases = (
            (panel(_ROW)[:-1], 'Malformed panel XML'),
            (b'<displayConfiguration>' + _ROW + b'</displayConfiguration>', 'one displayConfiguration/densityMapping'),
            (panel(_ROW.replace(b'2400', b'2399')), 'exactly one 1080x2400 density row'),
            (panel(_ROW * 2), 'exactly one 1080x2400 density row'),
            (panel(_ROW.replace(_OLD_DENSITY, _OLD_DENSITY * 2)), 'Unexpected 1080x2400 density row'),
            (panel(_ROW.replace(_OLD_DENSITY, _NEW_DENSITY)), 'Expected <density>392</density>'),
            (panel(_ROW.replace(b'>392<', b'>&#51;92<')), 'Expected <density>392</density>'),
        )
        for path in PANEL_PATHS:
            for source, error in cases:
                with self.subTest(path=path, source=source), self.assertRaisesRegex(ValueError, error):
                    stage.TRANSFORMS[path](source)

    def test_r29_tar_inputs(self):
        archive = Path(__file__).resolve().parent / 'work/dsu/r29/product.tar'
        if not archive.is_file():
            self.skipTest('r29 product TAR is unavailable')
        with tarfile.open(archive, 'r:') as product:
            members = {member.name.removeprefix('./'): member for member in product}
            with product.extractfile(members[r33.PROP_PATH]) as stream:
                prop = r33.patch_prop(stream.read())
            self.assertEqual(prop.splitlines().count(_PROP_LINE), 1)
            self.assertTrue(prop.endswith(_AGP_LINE))
            expected_prop = b''.join(
                line.replace(_PROP_LINE, b'ro.sf.lcd_density=380')
                if line.rstrip(b'\r\n') == _PROP_LINE else line
                for line in prop.splitlines(keepends=True)
            )
            self.assertEqual(stage.TRANSFORMS[r33.PROP_PATH](prop), expected_prop)
            for path in PANEL_PATHS:
                with self.subTest(path=path), product.extractfile(members[path]) as stream:
                    source = stream.read()
                    newline = b'\r\n' if b'\r\n' in source else b'\n'
                    row = newline.join((b'<width>1080</width>', b'            <height>2400</height>',
                                        b'            ' + _OLD_DENSITY))
                    self.assertEqual(source.count(row), 1)
                    self.assertEqual(stage.TRANSFORMS[path](source),
                                     source.replace(row, row.replace(_OLD_DENSITY, _NEW_DENSITY), 1))


if __name__ == '__main__':
    unittest.main()
