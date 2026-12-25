import json
import os
import shutil
import subprocess
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_dsu
import inspect_marble_version as versions
import preflight_r52 as preflight
import stage_r52_system as stage
from verify_dsu_r18 import verify_paths


class CombinedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = {name: stage.read(stage.IMAGE, name) for name in stage.system_plan()[0]}

    def test_baseline(self):
        self.assertEqual(preflight.baseline()[0]['system'], stage.IMAGE)
        for key in ('REPORT', 'SYSTEM_REPORT'):
            with patch.object(preflight, key, '0' * 64), self.assertRaises(ValueError):
                preflight.baseline()
        with self.assertRaises(ValueError):
            stage.system_plan('r51-card')
        with self.assertRaises(ValueError):
            stage.stage_system(stage.IMAGE, stage.IMAGE)
        with self.assertRaises(ValueError):
            stage.patch_tree(self.original[stage.TREE][:-1])

    def test_identification_requires_full_combination(self):
        keys = {v: k for k, v in versions.VERSIONS.items()}
        old, new = keys['r51-card'], keys[stage.RELEASE]
        changes = [i for i in range(len(old)) if old[i] != new[i]]
        self.assertEqual({versions.FILES[i] for i in changes}, set(self.original))
        for i in changes:
            mixed = list(new)
            mixed[i] = old[i]
            self.assertNotIn(tuple(mixed), versions.VERSIONS)

    def test_readback_report(self):
        previous = preflight.baseline()[1]['system_a']
        with TemporaryDirectory() as tmp, patch.object(preflight, 'WORK', Path(tmp)), \
                patch.object(preflight, 'baseline', side_effect=build_dsu.r51_inputs):
            path = Path(tmp) / 'r52-daily-trial/system-verification.json'
            path.parent.mkdir()
            valid = preflight.expected_report(previous, True)
            for invalid in (preflight.expected_report(previous, False), valid | {'mounted_readback': 1},
                            valid | {'modified_paths': []}, valid | {'payload_sha256': {}},
                            valid | {'baseline': {}}, valid | {'sha256': 'e' * 64}):
                path.write_text(json.dumps(invalid))
                with self.assertRaises(ValueError):
                    build_dsu.r52_inputs()
            path.write_text(json.dumps(valid))
            images, verified, name = build_dsu.r52_inputs()
            self.assertEqual(images['system'], path.with_name('system.img'))
            self.assertEqual(verified['system_a'], valid)
            self.assertTrue(name.endswith('-r52-daily-touch-power-trial.zip'))

    @unittest.skipIf(os.geteuid() == 0, '试装包入口不接受 root')
    def test_mount_required(self):
        for source in ('preflight', 'trial'):
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                shutil.copyfile('build_dsu_r52.sh', root / 'build_dsu_r52.sh')
                image = Path(f'work/dsu/r52-daily-{source}/system.img')
                (root / image).parent.mkdir(parents=True)
                (root / image).touch()
                result = subprocess.run(['bash', '-c', '''
                    python3() { return 0; }
                    fsck.erofs() { echo "fsck $*"; }
                    bash() { echo "readback $*"; return 71; }
                    source ./build_dsu_r52.sh
                '''], cwd=root, capture_output=True, text=True)
                self.assertEqual(result.returncode, 71, result.stderr)
                self.assertEqual(result.stdout.splitlines(), [f'fsck --extract {image}',
                    f'readback verify_dsu_r18.sh system r52-daily work/dsu/r51-card-trial/system.img {image}'])

    def test_combined_archive(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            old, new = root / 'old.tar', root / 'new.tar'
            before, after = root / 'before', root / 'after'
            for omit in (*self.original, None):
                with tarfile.open(old, 'w') as archive:
                    for name in ('.', 'system', 'system/bin', 'system/framework'):
                        entry = tarfile.TarInfo(name)
                        entry.type = tarfile.DIRTYPE
                        entry.mode = 0o755
                        archive.addfile(entry)
                    for path, data in self.original.items():
                        if path != omit:
                            entry = tarfile.TarInfo('./' + path)
                            entry.size = len(data)
                            entry.mode = 0o755 if path == stage.sync.PATH else 0o644
                            archive.addfile(entry, BytesIO(data))
                if omit:
                    with self.assertRaisesRegex(ValueError, 'Missing TAR entry'):
                        stage.stage_system(old, new)
                    self.assertFalse(new.exists())
            stage.stage_system(old, new)
            for path, dest in [(old, before), (new, after)]:
                with tarfile.open(path) as archive:
                    archive.extractall(dest, filter='data')
            report = verify_paths('system', before, after, stage.RELEASE)
            self.assertEqual(report['modified_paths'], sorted(self.original))
            self.assertEqual(report['payload_sha256'], stage.system_plan()[1])
            self.assertEqual(len(report['modified_paths']), 4)
            self.assertEqual(stage.metadata((after / stage.avatar.PATH).read_bytes()), (after / stage.TREE).read_bytes())
            with patch.object(stage, 'read', side_effect=lambda image, p: (image / p).read_bytes()):
                stage.check_payloads(after)
                (after / stage.TREE).write_bytes(self.original[stage.TREE])
                with self.assertRaises(ValueError):
                    stage.check_payloads(after)
            with self.assertRaises(ValueError):
                verify_paths('system', before, after, stage.RELEASE)
