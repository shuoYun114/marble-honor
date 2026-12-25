"""验证 r56 的独立产物目录、版本识别、预检与正式只读报告。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_dsu
import inspect_marble_version as versions
import preflight_r56 as flight
import stage_r56_system as stage


class TouchBundleTests(unittest.TestCase):
    def test_full_combination(self):
        self.assertEqual(set(stage.system_plan()[0]), {
            'system/bin/marble_refresh_sync.sh', 'system/framework/services-magic.jar'})
        with self.assertRaises(ValueError):
            stage.system_plan('touch-sync')
        keys = {v: k for k, v in versions.VERSIONS.items()}
        old, new = keys['r55-recovery'], keys[stage.RELEASE]
        changes = [i for i in range(len(old)) if old[i] != new[i]]
        self.assertEqual({versions.FILES[i]: new[i] for i in changes}, stage.system_plan()[1])
        for i in changes:
            mixed = list(new)
            mixed[i] = old[i]
            self.assertNotIn(tuple(mixed), versions.VERSIONS)

    def test_readback_report(self):
        previous = flight.baseline()[1]['system_a']
        with TemporaryDirectory() as tmp, patch.object(flight, 'WORK', Path(tmp)), \
                patch.object(flight, 'baseline', side_effect=build_dsu.r55_inputs):
            path = Path(tmp) / 'r56-touch-trial/system-verification.json'
            path.parent.mkdir()
            valid = flight.expected_report(previous, True)
            for invalid in (flight.expected_report(previous, False), valid | {'mounted_readback': 1},
                            valid | {'modified_paths': []}, valid | {'payload_sha256': {}},
                            valid | {'baseline': {}}, valid | {'sha256': 'e' * 64}):
                path.write_text(json.dumps(invalid))
                with self.assertRaises(ValueError):
                    build_dsu.r56_inputs()
            path.write_text(json.dumps(valid))
            images, verified, name = build_dsu.r56_inputs()
            self.assertEqual(images['system'], path.with_name('system.img'))
            self.assertEqual(verified['system_a'], valid)
            self.assertTrue(name.endswith('-r56-touch-boot-refresh-charge-trial.zip'))

    def test_preflight(self):
        previous = flight.baseline()[1]['system_a']
        with TemporaryDirectory() as tmp, patch.object(flight, 'WORK', Path(tmp)), \
                patch.object(flight, 'check_payloads') as check, patch.object(flight, 'verify_image') as verify:
            record = Path(tmp) / 'r56-touch-preflight/preflight.json'
            record.parent.mkdir()
            image = record.with_name('system.img')
            valid = flight.expected_report(previous, False)
            for change in ({'mounted_readback': 0}, {'comparison': {}}, {'baseline': {}}, {'bytes': 1}):
                record.write_text(json.dumps(valid | change))
                with self.assertRaises(ValueError):
                    flight.verify_candidate(image)
            record.write_text(json.dumps(valid))
            flight.verify_candidate(image)
            verify.assert_called_once_with(image, stage.RELEASE, flight.SIZE, flight.DIGEST)
            check.assert_called_once_with(image)

    def test_local_output(self):
        for variant, default in [('r56-touch', 'linux-dsu/DSU'), ('r55-recovery', 'DSU')]:
            for output in (None, 'alternate'):
                argv = ['build_dsu.py', '--' + variant, '--verify']
                if output:
                    argv.extend(['--output-dir', output])
                with patch('sys.argv', argv), patch.object(build_dsu, variant[:3] + '_inputs', return_value=({}, {}, 'sample')), \
                        patch.object(build_dsu, 'build_or_verify') as build:
                    build_dsu.main()
                    build.assert_called_once_with(Path(output) if output else build_dsu.ROOT / default,
                                                  True, {}, {}, 'sample')

    @unittest.skipIf(os.geteuid() == 0, '试装包入口不接受 root')
    def test_mount_required(self):
        for source in ('preflight', 'trial'):
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                shutil.copyfile('build_dsu_r56.sh', root / 'build_dsu_r56.sh')
                image = Path(f'linux-dsu/r56-touch-{source}/system.img')
                (root / image).parent.mkdir(parents=True)
                (root / image).touch()
                result = subprocess.run(['bash', '-c', '''
                    python3() { return 0; }
                    fsck.erofs() { echo "fsck $*"; }
                    bash() { echo "readback $*"; return 71; }
                    source ./build_dsu_r56.sh
                '''], cwd=root, capture_output=True, text=True)
                self.assertEqual(result.returncode, 71, result.stderr)
                self.assertEqual(result.stdout.splitlines(), [f'fsck --extract {image}',
                    f'readback verify_dsu_r18.sh system r56-touch work/dsu/r55-recovery-trial/system.img {image}'])
