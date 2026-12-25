from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_dsu
import preflight_r49
from prepare_dsu_r18 import WORK
import stage_r49_system as stage
from verify_dsu_r18 import verify_paths

IMAGE = WORK / 'r48-blur-trial/system.img'


class RecheckTests(unittest.TestCase):
    @unittest.skipIf(os.geteuid() == 0, 'r49 构建入口拒绝 root')
    def test_existing_trial_requires_successful_remount(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copyfile('build_dsu_r49.sh', root / 'build_dsu_r49.sh')
            trial = root / 'work/dsu/r49-sim-trial'
            trial.mkdir(parents=True)
            (trial / 'system.img').touch()
            result = subprocess.run(['bash', '-c', '''
                python3() { return 0; }
                fsck.erofs() { printf 'fsck %s\\n' "$*"; }
                bash() { printf 'readback %s\\n' "$*"; return 71; }
                source ./build_dsu_r49.sh
            '''], cwd=root, capture_output=True, text=True)
            self.assertEqual(result.returncode, 71, result.stderr)
            self.assertEqual(result.stdout.splitlines(), [
                'fsck --extract work/dsu/r49-sim-trial/system.img',
                'readback verify_dsu_r18.sh system r49-sim work/dsu/r48-blur-trial/system.img '
                'work/dsu/r49-sim-trial/system.img'])


@unittest.skipUnless(IMAGE.is_file(), '需 r48-blur 发布镜像')
class StageTests(unittest.TestCase):
    def test_original_baseline(self):
        self.assertEqual(preflight_r49.baseline()[0]['system'], IMAGE)
        for key in ('REPORT', 'SYSTEM_REPORT'):
            with patch.object(preflight_r49, key, '0' * 64), self.assertRaises(ValueError):
                preflight_r49.baseline()
        with self.assertRaises(ValueError):
            stage.stage_system(IMAGE, IMAGE)
        with self.assertRaises(ValueError):
            stage.system_plan('r48-blur')

    def test_sim_report_cannot_use_touch_only_or_preflight(self):
        with TemporaryDirectory() as tmp, patch.object(preflight_r49, 'WORK', Path(tmp)), \
                patch.object(preflight_r49, 'baseline', side_effect=build_dsu.r48_inputs):
            path = Path(tmp) / 'r49-sim-trial/system-verification.json'
            path.parent.mkdir()
            previous = build_dsu.r48_inputs()[1]['system_a']
            report = preflight_r49.expected_report(previous, True)
            for invalid in (report | {'release': stage.RELEASE}, report | {'mounted_readback': 1},
                            report | {'payload_sha256': stage.system_plan()[1]},
                            preflight_r49.expected_report(previous, False)):
                path.write_text(json.dumps(invalid))
                with self.assertRaises(ValueError):
                    build_dsu.r49_inputs()
            path.write_text(json.dumps(report))
            images, _, name = build_dsu.r49_inputs()
            self.assertEqual(images['system'], path.with_name('system.img'))
            self.assertIn('-r49-sim-', name)

    def test_sim_jar_and_tree_are_paired(self):
        import r49_sim_retry as retry
        transforms, pins = stage.system_plan(stage.SIM_RELEASE)
        self.assertEqual(transforms, {stage.PATH: stage.patch, retry.SIM: retry.patch,
                                      retry.SIM + retry.META: retry.patch_meta})
        self.assertEqual(pins, {stage.PATH: stage.TARGET, **retry.PINS})
        self.assertEqual(stage.system_plan(), ({stage.PATH: stage.patch}, {stage.PATH: stage.TARGET}))

    def test_combined_archive_and_missing_tree(self):
        import r49_sim_retry as retry
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            old, new = root / 'before.tar', root / 'after.tar'
            before, after = root / 'before', root / 'after'
            pins = {stage.PATH: stage.TARGET, **retry.PINS}
            with tarfile.open(old, 'w') as archive:
                for directory in ('.', 'system', 'system/framework'):
                    info = tarfile.TarInfo(directory)
                    info.type = tarfile.DIRTYPE
                    info.mode = 0o755
                    archive.addfile(info)
                for name in pins:
                    data = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + name, IMAGE])
                    info = tarfile.TarInfo('./' + name)
                    info.size = len(data)
                    archive.addfile(info, BytesIO(data))
            stage.stage_system(old, new, release=stage.SIM_RELEASE)
            for path, dest in ((old, before), (new, after)):
                with tarfile.open(path) as archive:
                    archive.extractall(dest, filter='data')
            report = verify_paths('system', before, after, stage.SIM_RELEASE)
            self.assertEqual(report['payload_sha256'], pins)
            self.assertEqual(report['modified_paths'], sorted(pins))
            (after / (retry.SIM + retry.META)).unlink()
            with self.assertRaises(ValueError):
                verify_paths('system', before, after, stage.SIM_RELEASE)

    def test_only_framework_jar_changes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            old, new = root / 'before.tar', root / 'after.tar'
            with tarfile.open(old, 'w') as archive:
                for directory in ('.', 'system', 'system/framework'):
                    info = tarfile.TarInfo(directory)
                    info.type = tarfile.DIRTYPE
                    info.mode = 0o755
                    archive.addfile(info)
                for name in (stage.PATH, preflight_r49.PROP):
                    data = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + name, IMAGE])
                    info = tarfile.TarInfo('./' + name)
                    info.size = len(data)
                    archive.addfile(info, BytesIO(data))
            stage.stage_system(old, new)
            before, after = root / 'before', root / 'after'
            for path, dest in ((old, before), (new, after)):
                with tarfile.open(path) as archive:
                    archive.extractall(dest, filter='data')
            report = verify_paths('system', before, after, stage.RELEASE)
            self.assertEqual(report['payload_sha256'], {stage.PATH: stage.TARGET})
            self.assertEqual(report['modified_paths'], [stage.PATH])
            self.assertEqual(report['added_paths'], [])
            (after / stage.PATH).chmod(0o600)
            with self.assertRaises(ValueError):
                verify_paths('system', before, after, stage.RELEASE)
