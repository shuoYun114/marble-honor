import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_dsu
import preflight_r47 as candidate


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pin = {'bytes': 100, 'sha256': 'a' * 64}

    def baseline(self):
        return {'system': 'old', 'vendor': 'same'}, {'system_a': self.pin}, 'r46'

    def test_readback_required(self):
        directory = self.root / 'r47-window-trial'
        directory.mkdir()
        report = directory / 'system-verification.json'
        valid = candidate.expected_report(self.pin, True)
        with patch.object(build_dsu, 'r47_baseline', self.baseline), patch('prepare_dsu_r18.WORK', self.root):
            for change in ({'mounted_readback': False}, {'mounted_readback': 1}, {'baseline': {}},
                           {'release': 'r47-sim'}, {'base_paths_verified': 34034}, {'added_paths': ['other']},
                           {'payload_sha256': {}}, {'sha256': 'a' * 64}, {'bytes': 123}, {'removed_paths': ['a']}):
                report.write_text(json.dumps(valid | change))
                with self.subTest(change=change), self.assertRaisesRegex(ValueError, '正式挂载'):
                    build_dsu.r47_inputs()
            report.write_text(json.dumps(valid))
            images, verified, name = build_dsu.r47_inputs()
            self.assertEqual(images['system'], directory / 'system.img')
            self.assertEqual(images['vendor'], 'same')
            self.assertEqual(verified['system_a'], valid)
            self.assertIn('r47-window', name)

    def test_preflight_must_match(self):
        directory = self.root / 'r47-window-preflight'
        directory.mkdir()
        record = directory / 'preflight.json'
        valid = candidate.expected_report(self.pin, False)
        image = directory / 'system.img'
        with patch.object(candidate, 'WORK', self.root), patch.object(candidate, 'r47_baseline', self.baseline), \
                patch.object(candidate, 'verify_image') as verify, patch.object(candidate, 'check_payloads') as check:
            for change in ({'mounted_readback': True}, {'baseline': {}}, {'comparison': {}}, {'sha256': ''}):
                record.write_text(json.dumps(valid | change))
                with self.subTest(change=change), self.assertRaisesRegex(ValueError, '预检报告'):
                    candidate.verify_candidate(image)
            record.write_text(json.dumps(valid))
            candidate.verify_candidate(image)
            verify.assert_called_once_with(image, 'r47-window', candidate.SIZE, candidate.DIGEST)
            check.assert_called_once_with(image, release='r47-window')
