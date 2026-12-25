"""组合预检使用 r52 实际三份文件，并拒绝混用旧树或旧脚本。"""
from io import BytesIO
from pathlib import Path
import tarfile
import os, json, shutil, subprocess
import build_dsu
import inspect_marble_version as versions
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import stage_r53_system as stage
import preflight_r53 as flight
import preflight_stability as base
from verify_dsu_r18 import verify_paths


class StabilityTests(unittest.TestCase):
    def test_release_pins(self):
        self.assertEqual(flight.baseline()[0]['system'], stage.IMAGE)
        for key in ('REPORT', 'SYSTEM_REPORT'):
            with patch.object(base, key, '0' * 64), self.assertRaises(ValueError):
                flight.baseline()
        with self.assertRaises(ValueError):
            stage.system_plan('r52-daily')
        with self.assertRaises(ValueError):
            stage.patch_tree(b'')

    def test_combined_payload(self):
        paths = (stage.freezer.PATH, stage.TREE, stage.sync.PATH)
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
                    entry.mode = 0o755 if path == stage.sync.PATH else 0o644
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

    def test_identification_requires_full_combination(self):
        keys = {v: k for k, v in versions.VERSIONS.items()}
        old, new = keys['r52-daily'], keys[stage.RELEASE]
        changes = [i for i in range(len(old)) if old[i] != new[i]]
        self.assertEqual({versions.FILES[i] for i in changes}, set(stage.system_plan()[0]))
        for i in changes:
            mixed = list(new)
            mixed[i] = old[i]
            self.assertNotIn(tuple(mixed), versions.VERSIONS)

    def test_readback_report(self):
        previous = flight.baseline()[1]['system_a']
        with TemporaryDirectory() as tmp, patch.object(flight, 'WORK', Path(tmp)), \
                patch.object(flight, 'baseline', side_effect=build_dsu.r52_inputs):
            path = Path(tmp) / 'r53-stability-trial/system-verification.json'
            path.parent.mkdir()
            valid = flight.expected_report(previous, True)
            for invalid in (flight.expected_report(previous, False), valid | {'mounted_readback': 1},
                            valid | {'modified_paths': []}, valid | {'payload_sha256': {}},
                            valid | {'baseline': {}}, valid | {'sha256': 'e' * 64}):
                path.write_text(json.dumps(invalid))
                with self.assertRaises(ValueError):
                    build_dsu.r53_inputs()
            path.write_text(json.dumps(valid))
            images, verified, name = build_dsu.r53_inputs()
            self.assertEqual(images['system'], path.with_name('system.img'))
            self.assertEqual(verified['system_a'], valid)
            self.assertTrue(name.endswith('-r53-stability-freezer-display-trial.zip'))

    @unittest.skipIf(os.geteuid() == 0, '试装包入口不接受 root')
    def test_mount_required(self):
        for source in ('preflight', 'trial'):
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                shutil.copyfile('build_dsu_r53.sh', root / 'build_dsu_r53.sh')
                image = Path(f'work/dsu/r53-stability-{source}/system.img')
                (root / image).parent.mkdir(parents=True)
                (root / image).touch()
                result = subprocess.run(['bash', '-c', '''
                    python3() { return 0; }
                    fsck.erofs() { echo "fsck $*"; }
                    bash() { echo "readback $*"; return 71; }
                    source ./build_dsu_r53.sh
                '''], cwd=root, capture_output=True, text=True)
                self.assertEqual(result.returncode, 71, result.stderr)
                self.assertEqual(result.stdout.splitlines(), [f'fsck --extract {image}',
                    f'readback verify_dsu_r18.sh system r53-stability work/dsu/r52-daily-trial/system.img {image}'])
