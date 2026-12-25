"""r46 正式回读后，镜像和报告必须一起出现。"""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_dsu
import preflight_r46 as preflight
from verify_dsu_r18 import publish_r46 as publish


class PublishTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.image = self.root / 'candidate.img'
        self.image.write_bytes(b'candidate')
        self.destination = self.root / 'r46'
        self.report = {'bytes': 9, 'sha256': sha256(b'candidate').hexdigest()}

    def test_interrupted_copy_is_retryable(self):
        def interrupted(src, dst):
            Path(dst).write_bytes(b'partial')
            raise OSError('full')

        with patch('shutil.copyfile', interrupted), self.assertRaisesRegex(OSError, 'full'):
            publish(self.image, self.report, self.destination)
        self.assertFalse(self.destination.exists())
        publish(self.image, self.report, self.destination)
        self.assertEqual((self.destination / 'system.img').read_bytes(), b'candidate')
        self.assertEqual(json.loads((self.destination / 'system-verification.json').read_text()), self.report)

    def test_changed_image_rejected(self):
        self.image.write_bytes(b'otherdata')
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            publish(self.image, self.report, self.destination)
        self.assertFalse(self.destination.exists())

    def test_no_overwrite(self):
        self.destination.mkdir()
        old = self.destination / 'system.img'
        old.write_bytes(b'previous')
        with self.assertRaises(FileExistsError):
            publish(self.image, self.report, self.destination)
        self.assertEqual(old.read_bytes(), b'previous')

    def test_preflight_reuse_checks_pins_before_mount(self):
        saved = self.root / 'r46-preflight'
        saved.mkdir()
        baseline = {'bytes': 10, 'sha256': 'a' * 64}
        expected = preflight.EXPECTED_MODIFIED_SHA256
        comparison = dict(release='r46', base_paths_verified=34035, added_paths=[],
                          modified_paths=sorted(expected), payload_sha256=expected)
        record = dict(self.report, baseline=baseline, comparison=comparison, mounted_readback=False)
        path = saved / 'preflight.json'
        with patch.object(preflight, 'WORK', self.root), \
                patch.object(preflight, 'CANDIDATE_BYTES', self.report['bytes']), \
                patch.object(preflight, 'CANDIDATE_SHA256', self.report['sha256']), \
                patch.object(preflight, 'r46_baseline', return_value=({}, {'system_a': baseline}, '')), \
                patch.object(preflight, 'check_payloads') as check:
            for drift in ({'mounted_readback': True}, {'baseline': {}}, {'sha256': 'b' * 64},
                          {'bytes': 8}, {'comparison': dict(comparison, payload_sha256={})},
                          {'comparison': dict(comparison, base_paths_verified=34034)}):
                path.write_text(json.dumps({**record, **drift}))
                with self.subTest(drift=drift), self.assertRaisesRegex(ValueError, '预检报告'):
                    preflight.verify_saved_candidate(self.image)
            path.write_text(json.dumps(record))
            preflight.verify_saved_candidate(self.image)
            check.assert_called_once_with(self.image)
            self.image.write_bytes(b'otherdata')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                preflight.verify_saved_candidate(self.image)

    def test_variant_preflight_rejects_mixed_reports(self):
        baseline = {'bytes': 10, 'sha256': 'a' * 64}
        for release in ('r46-avatar', 'r46-compat'):
            saved = self.root / f'{release}-preflight'
            saved.mkdir()
            _, pins = preflight.system_plan(release)
            comparison = dict(release=release, base_paths_verified=34035, added_paths=[],
                              modified_paths=sorted(pins), payload_sha256=pins)
            size, digest = preflight.VARIANT_PINS[release]
            record = dict(bytes=size, sha256=digest, baseline=baseline,
                          comparison=comparison, mounted_readback=False)
            path = saved / 'preflight.json'
            with self.subTest(release=release), patch.object(preflight, 'WORK', self.root), \
                    patch.object(preflight, 'r46_baseline', return_value=({}, {'system_a': baseline}, '')), \
                    patch.object(preflight, 'verify_image') as verify, patch.object(preflight, 'check_payloads') as check:
                for bad in (dict(comparison, release='r46'),
                            dict(comparison, payload_sha256=preflight.EXPECTED_MODIFIED_SHA256)):
                    path.write_text(json.dumps(dict(record, comparison=bad)))
                    with self.assertRaisesRegex(ValueError, '预检报告'):
                        preflight.verify_saved_candidate(self.image, release=release)
                path.write_text(json.dumps(record))
                preflight.verify_saved_candidate(self.image, release=release)
                verify.assert_called_once_with(self.image, f'{release} system preflight', size, digest)
                check.assert_called_once_with(self.image, release=release)

    def test_variant_readback_isolation(self):
        baseline = {'bytes': 10, 'sha256': 'a' * 64}
        for release in ('r46-avatar', 'r46-compat'):
            _, pins = preflight.system_plan(release)
            report = dict(release=release, baseline=baseline, modified_paths=sorted(pins),
                          added_paths=[], payload_sha256=pins)
            with self.subTest(release=release), patch('prepare_dsu_r18.WORK', self.root), \
                    patch.object(build_dsu, 'r46_baseline', side_effect=lambda: ({}, {'system_a': baseline}, '')), \
                    patch('inspect_dsu_inputs.load_json', return_value=report) as read:
                images, verified, name = build_dsu.r46_inputs(release)
                target = self.root / f'{release}-trial'
                read.assert_called_once_with(target / 'system-verification.json')
                self.assertEqual(images['system'], target / 'system.img')
                self.assertEqual(verified['system_a'], report)
                self.assertIn(f'-{release}-', name)
                with self.assertRaisesRegex(ValueError, 'r46 system'):
                    build_dsu.r46_inputs()
                read.return_value = dict(report, payload_sha256=preflight.EXPECTED_MODIFIED_SHA256)
                with self.assertRaisesRegex(ValueError, release):
                    build_dsu.r46_inputs(release)
