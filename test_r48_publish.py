import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_dsu
import preflight_r48


class PackageTests(unittest.TestCase):
    def test_preflight_requires_json_boolean(self):
        pin = {'bytes': 10, 'sha256': 'a' * 64}
        with TemporaryDirectory() as tmp, patch.object(preflight_r48, 'WORK', Path(tmp)), \
                patch.object(preflight_r48, 'baseline', return_value=({}, {'system_a': pin}, 'r47')), \
                patch.object(preflight_r48, 'verify_image') as verify, patch.object(preflight_r48, 'check_payloads'):
            path = Path(tmp) / 'r48-blur-preflight/preflight.json'
            path.parent.mkdir()
            valid = preflight_r48.expected_report(pin, False)
            path.write_text(json.dumps(valid | {'mounted_readback': 0}))
            with self.assertRaises(ValueError):
                preflight_r48.verify_candidate(path.with_name('system.img'))
            verify.assert_not_called()
            path.write_text(json.dumps(valid))
            preflight_r48.verify_candidate(path.with_name('system.img'))
            verify.assert_called_once()

    def test_mount_and_image_pins(self):
        pin = {'bytes': 10, 'sha256': 'a' * 64}

        def previous():
            return {'system': 'old', 'product': 'unchanged'}, {'system_a': pin}, 'r47-window'

        with TemporaryDirectory() as tmp, patch.object(preflight_r48, 'WORK', Path(tmp)), \
                patch.object(preflight_r48, 'baseline', previous):
            path = Path(tmp) / 'r48-blur-trial/system-verification.json'
            path.parent.mkdir()
            valid = preflight_r48.expected_report(pin, True)
            for change in ({'mounted_readback': 1}, {'added_paths': ['x']}, {'baseline': {}},
                           {'payload_sha256': {}}, {'sha256': ''}, {'base_paths_verified': 0},
                           {'release': 'r47-window'}, {'modified_paths': []}, {'bytes': 123}):
                path.write_text(json.dumps(valid | change))
                with self.subTest(change=change), self.assertRaises(ValueError):
                    build_dsu.r48_inputs()
            path.write_text(json.dumps(preflight_r48.expected_report(pin, False)))
            with self.assertRaises(ValueError):
                build_dsu.r48_inputs()
            path.write_text(json.dumps(valid))
            images, verified, name = build_dsu.r48_inputs()
            self.assertEqual(images, {'system': path.with_name('system.img'), 'product': 'unchanged'})
            self.assertEqual(verified['system_a'], valid)
            self.assertIn('-r48-blur-', name)

    def test_reject_mixed_variants(self):
        with patch('sys.argv', ['build_dsu.py', '--r47-window', '--r48-blur']), \
                patch('sys.stderr'), self.assertRaises(SystemExit) as failure:
            build_dsu.main()
        self.assertEqual(failure.exception.code, 2)
