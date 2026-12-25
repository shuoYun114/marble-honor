import tarfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import stage_r33_agp_default as stage

FALLBACK = b'msc.agp.screen_default_freq=2\n'


class AgpDefaultTest(unittest.TestCase):
    def test_pinned_product_appends_exactly_one_line(self):
        archive = Path(__file__).resolve().parent / 'work/dsu/r29/product.tar'
        if not archive.is_file():
            self.skipTest('r29 product TAR is unavailable')
        with tarfile.open(archive, 'r:') as product:
            record = next(item for item in product if item.name.removeprefix('./') == stage.PROP_PATH)
            with product.extractfile(record) as stream:
                source = stream.read()
        self.assertEqual(stage.PROP_PATH, 'etc/build.prop')
        self.assertEqual(sha256(source).hexdigest(), stage.PROP_SHA256)
        candidate = stage.patch_prop(source)
        self.assertEqual(candidate, source + FALLBACK)
        self.assertEqual(candidate.splitlines().count(FALLBACK.rstrip(b'\n')), 1)
        self.assertEqual(sha256(candidate).hexdigest(), stage.PROP_PATCHED_SHA256)
        for rejected in (source + b'\n', candidate):
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                stage.patch_prop(rejected)

    def test_preserves_comments_other_keys_and_original_bytes(self):
        source = (b'# msc.agp.screen_default_freq=0\n'
                  b'msc.agp.screen_default_freq.other=0\n'
                  b'example=\xff\n')
        expected = source + FALLBACK
        with patch.object(stage, 'PROP_SHA256', sha256(source).hexdigest()):
            with self.assertRaisesRegex(ValueError, 'r33 product.*SHA-256'):
                stage.patch_prop(source)
            with patch.object(stage, 'PROP_PATCHED_SHA256', sha256(expected).hexdigest()):
                self.assertEqual(stage.patch_prop(source), expected)

    def test_rejects_existing_assignment_even_if_re_pinned(self):
        for source in (FALLBACK, b'  msc.agp.screen_default_freq \t=1\n'):
            with self.subTest(source=source), patch.object(stage, 'PROP_SHA256', sha256(source).hexdigest()):
                with self.assertRaisesRegex(ValueError, 'already defines msc.agp.screen_default_freq'):
                    stage.patch_prop(source)

    def test_rejects_unterminated_input_even_if_re_pinned(self):
        source = b'example=old'
        with patch.object(stage, 'PROP_SHA256', sha256(source).hexdigest()):
            with self.assertRaisesRegex(ValueError, 'must end with a newline'):
                stage.patch_prop(source)
