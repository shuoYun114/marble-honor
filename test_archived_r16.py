import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import archived_r16


class ArchivedR16Test(unittest.TestCase):
    def test_only_the_five_verified_partition_entries(self):
        expected = {
            'system.img': (6895898624, 'eca77b627ce03465dc3247a3d84724757c309d438f45cd2e28fb7c0aa7b180a9'),
            'system_ext.img': (127868928, '0600664b9e0337e3ab4cc1fa64e14de994ea2266e2eea0a9f6b9896793204c62'),
            'product.img': (171728896, '85a81ff16ea7a7122385710f6ea7ef6d0665616d1cf6c74aeb13f1ad2e39ea45'),
            'vendor.img': (1626566656, '463fe7b2608735eecdacc5ee1ad0c1b9fc5148dcdcf879cda890bf55c1028aa1'),
            'odm.img': (87920640, '3ecd55b739b5536cfb0e461de453ea7e5fb106f96313e0a02acfd3aa94272e2c'),
        }
        self.assertEqual(archived_r16.r16_entries(), {'entries': {
            name: {'bytes': size, 'sha256': digest} for name, (size, digest) in expected.items()
        }})

    def test_each_source_is_pinned_before_image_verification(self):
        read_bytes = Path.read_bytes
        for source in ('work/dsu/r17/dsu-inputs.json', 'work/dsu/r15/system-verification.json',
                       'work/dsu/r5/system-ext-verification.json', 'work/dsu/r16/product-verification.json',
                       'work/dsu/r16/vendor-verification.json', 'inputs-and-images.json'):
            def altered(path):
                raw = read_bytes(path)
                if path == archived_r16.ROOT / source:
                    return raw.replace(b':', b';', 1)
                return raw

            with self.subTest(source=source), patch.object(Path, 'read_bytes', altered):
                with self.assertRaisesRegex(ValueError, 'SHA-256'):
                    archived_r16.r16_entries()

    def test_rejects_wrong_partition_path_or_invalid_size(self):
        path = archived_r16.ROOT / 'work/dsu/r17/dsu-inputs.json'
        for field, value in [('image', 'work/base/system.img'), ('bytes', 6895898624.0)]:
            inventory = json.loads(path.read_bytes())
            inventory['images']['r16_system'][field] = value
            with self.subTest(field=field), patch.object(archived_r16, '_report', return_value=inventory):
                with self.assertRaisesRegex(ValueError, 'system.img'):
                    archived_r16.r16_entries()

    def test_rejects_disagreement_between_reports(self):
        inventory = json.loads((archived_r16.ROOT / 'work/dsu/r17/dsu-inputs.json').read_bytes())
        other = {'bytes': inventory['images']['r16_system']['bytes'], 'sha256': '0' * 64}
        with patch.object(archived_r16, '_report', side_effect=[inventory, other]):
            with self.assertRaisesRegex(ValueError, 'system.img'):
                archived_r16.r16_entries()

    def test_valid_reports_cannot_replace_missing_images(self):
        open_file = Path.open

        def without_images(path, *args, **kwargs):
            if path.suffix == '.img':
                raise FileNotFoundError(str(path))
            return open_file(path, *args, **kwargs)

        with patch.object(Path, 'open', without_images):
            with self.assertRaises(FileNotFoundError):
                archived_r16.r16_entries()

    def test_rejects_same_size_change_in_last_block(self):
        # Use a small read-only file and corrupt only the expected last byte.
        path = Path(__file__)
        data = path.read_bytes()
        digest = hashlib.sha256(data[:-1] + bytes([data[-1] ^ 1])).hexdigest()
        with patch.object(archived_r16, 'CHUNK_SIZE', 64):
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                archived_r16._verify_image(path.name, {'bytes': len(data), 'sha256': digest})


if __name__ == '__main__':
    unittest.main()
