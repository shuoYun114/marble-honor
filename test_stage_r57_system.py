"""以 r56 实际载荷为输入，核验电话框架组合及拒绝混装。"""
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import os
import json
import shutil
import subprocess
import build_dsu
import inspect_marble_version as versions
import preflight_r57 as flight
import stage_r57_system as stage
from verify_dsu_r18 import verify_paths


class CarrierBundleTests(unittest.TestCase):
    def test_release_pins(self):
        self.assertEqual(stage.baseline()[0]['system'], stage.IMAGE)
        for key in ('REPORT', 'SYSTEM_REPORT'):
            with patch.object(stage, key, '0' * 64), self.assertRaises(ValueError):
                stage.baseline()
        with patch.object(stage, 'MODULES', (stage.card, stage.card)), self.assertRaises(ValueError):
            stage.system_plan()
        with self.assertRaises(ValueError): stage.system_plan('r56-touch')
        self.assertEqual(set(stage.system_plan()[0]), {
            'system/framework/' + name + '.jar' + suffix
            for name in ('telephony-common', 'hnTelephony-common') for suffix in ('', '.fsv_meta')})

    def test_combined_payload(self):
        paths = tuple(stage.system_plan()[0])
        with TemporaryDirectory() as temp:
            root = Path(temp)
            old, new = root / 'old.tar', root / 'new.tar'
            before, after = root / 'before', root / 'after'
            with tarfile.open(old, 'w') as archive:
                for name in ('.', 'system', 'system/bin', 'system/framework'):
                    entry = tarfile.TarInfo(name)
                    entry.type = tarfile.DIRTYPE
                    entry.mode = 0o755
                    archive.addfile(entry)
                for path in paths:
                    entry = tarfile.TarInfo('./' + path)
                    data = stage.read(stage.IMAGE, path)
                    entry.size = len(data)
                    entry.mode = 0o644
                    archive.addfile(entry, BytesIO(data))
            stage.stage_system(old, new)
            for output in (old, new):
                with self.assertRaises(FileExistsError):
                    stage.stage_system(old, output)
            for path, target in ((old, before), (new, after)):
                with tarfile.open(path) as archive:
                    archive.extractall(target, filter='data')
            report = verify_paths('system', before, after, stage.RELEASE)
            self.assertEqual(report['modified_paths'], sorted(paths))
            self.assertEqual(report['payload_sha256'], stage.system_plan()[1])
            with patch.object(stage, 'read', side_effect=lambda image, p: (image / p).read_bytes()):
                stage.check_payloads(after)
                for path in paths:
                    target = after / path
                    saved = target.read_bytes()
                    target.write_bytes((before / path).read_bytes())
                    with self.assertRaises(ValueError):
                        stage.check_payloads(after)
                    target.write_bytes(saved)

    def test_combination_required(self):
        keys = {v: k for k, v in versions.VERSIONS.items()}
        old, new = keys['r56-touch'], keys[stage.RELEASE]
        changes = [i for i in range(len(old)) if old[i] != new[i]]
        self.assertEqual({versions.FILES[i]: new[i] for i in changes}, stage.system_plan()[1])
        for i in changes:
            mixed = list(new)
            mixed[i] = old[i]
            self.assertNotIn(tuple(mixed), versions.VERSIONS)

    def test_readback_report(self):
        previous = flight.baseline()[1]['system_a']
        with TemporaryDirectory() as tmp, patch.object(flight, 'WORK', Path(tmp)), \
                patch.object(flight, 'baseline', side_effect=build_dsu.r56_inputs):
            path = Path(tmp) / 'r57-carrier-trial/system-verification.json'
            path.parent.mkdir()
            valid = flight.expected_report(previous, True)
            for invalid in (flight.expected_report(previous, False), valid | {'mounted_readback': 1},
                            valid | {'modified_paths': []}, valid | {'payload_sha256': {}},
                            valid | {'baseline': {}}, valid | {'sha256': 'e' * 64}):
                path.write_text(json.dumps(invalid))
                with self.assertRaises(ValueError):
                    build_dsu.r57_inputs()
            path.write_text(json.dumps(valid))
            images, verified, name = build_dsu.r57_inputs()
            self.assertEqual(images['system'], path.with_name('system.img'))
            self.assertEqual(verified['system_a'], valid)
            self.assertTrue(name.endswith('-r57-carrier-sim-ims-trial.zip'))

    def test_preflight(self):
        previous = flight.baseline()[1]['system_a']
        with TemporaryDirectory() as tmp, patch.object(flight, 'WORK', Path(tmp)), \
                patch.object(flight, 'check_payloads') as check, patch.object(flight, 'verify_image') as verify:
            record = Path(tmp) / 'r57-carrier-preflight/preflight.json'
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
        for variant, default in [('r57-carrier', 'linux-dsu/DSU'), ('r55-recovery', 'DSU')]:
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
                shutil.copyfile('build_dsu_r57.sh', root / 'build_dsu_r57.sh')
                image = Path(f'linux-dsu/r57-carrier-{source}/system.img')
                (root / image).parent.mkdir(parents=True)
                (root / image).touch()
                result = subprocess.run(['bash', '-c', '''
                    python3() { return 0; }
                    fsck.erofs() { echo "fsck $*"; }
                    bash() { echo "readback $*"; return 71; }
                    source ./build_dsu_r57.sh
                '''], cwd=root, capture_output=True, text=True)
                self.assertEqual(result.returncode, 71, result.stderr)
                self.assertEqual(result.stdout.splitlines(), [f'fsck --extract {image}',
                    f'readback verify_dsu_r18.sh system r57-carrier linux-dsu/r56-touch-trial/system.img {image}'])
