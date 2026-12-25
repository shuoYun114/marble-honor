from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from struct import unpack_from
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_dsu
import inspect_marble_version
import preflight_r50 as preflight
import r46_freezer
import stage_r50_system as stage
from verify_dsu_r18 import verify_paths


@unittest.skipUnless(stage.IMAGE.is_file(), '需保留 r49-sim 镜像')
class TreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jar = stage.read(stage.IMAGE, stage.JAR)
        cls.old = stage.read(stage.IMAGE, stage.PATH)

    def test_tree_matches_each_block(self):
        tree = stage.patch_tree(self.old)
        self.assertEqual(unpack_from('<IBBBBIQ', tree), (1, 1, 1, 12, 0, 0, len(self.jar)))
        self.assertEqual(tree[52:4096], bytes(4096-52))
        self.assertEqual(len(tree), 65 * 4096)
        # 从根向下独立验证每一级，包括每一页末尾的补零。
        for parent, children in ((tree[20:52], tree[4096:8192]),
                                 (tree[4096:8192], tree[8192:]), (tree[8192:], self.jar)):
            used = 0
            for start in range(0, len(children), 4096):
                digest = sha256(children[start:start+4096].ljust(4096, b'\0')).digest()
                self.assertEqual(parent[used:used+32], digest)
                used += 32
            self.assertEqual(parent[used:], bytes(len(parent)-used))
        self.assertEqual(sha256(tree).hexdigest(), stage.TARGET)

    def test_original_tree_is_r45(self):
        original = stage.read(stage.WORK / 'r45/system.img', stage.JAR)
        self.assertEqual(sha256(original).hexdigest(), r46_freezer.SOURCE)
        self.assertEqual(stage.metadata(original), self.old)
        self.assertNotEqual(self.old, stage.metadata(self.jar))

    def test_reject_drift_and_reapplication(self):
        with self.assertRaises(ValueError):
            stage.check_payloads(stage.IMAGE)
        for data in (self.old[:-1], stage.metadata(self.jar)):
            with self.assertRaises(ValueError):
                stage.patch_tree(data)
        with self.assertRaises(ValueError):
            stage.system_plan('r49-sim')
        with self.assertRaises(ValueError):
            stage.stage_system(stage.IMAGE, stage.IMAGE)

    def test_stage_and_verify_actual_pair(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            old, new = root / 'old.tar', root / 'new.tar'
            before, after = root / 'before', root / 'after'
            for jar in (self.jar[:-1], self.jar):
                with tarfile.open(old, 'w') as archive:
                    for directory in ('.', 'system', 'system/framework'):
                        entry = tarfile.TarInfo(directory)
                        entry.type = tarfile.DIRTYPE
                        entry.mode = 0o755
                        archive.addfile(entry)
                    for path, data in ((stage.PATH, self.old), (stage.JAR, jar)):
                        entry = tarfile.TarInfo('./' + path)
                        entry.size = len(data)
                        archive.addfile(entry, BytesIO(data))
                if jar != self.jar:
                    with self.assertRaises(ValueError):
                        stage.stage_system(old, new)
                    self.assertFalse(new.exists())
            stage.stage_system(old, new)
            for path, dest in ((old, before), (new, after)):
                with tarfile.open(path) as archive:
                    archive.extractall(dest, filter='data')
            report = verify_paths('system', before, after, stage.RELEASE)
            self.assertEqual(report['modified_paths'], [stage.PATH])
            self.assertEqual(report['payload_sha256'], {stage.PATH: stage.TARGET})
            self.assertEqual((after / stage.JAR).read_bytes(), self.jar)
            (after / stage.PATH).write_bytes(self.old)
            with self.assertRaises(ValueError):
                verify_paths('system', before, after, stage.RELEASE)

    def test_pair_required(self):
        with TemporaryDirectory() as tmp:
            old, new = Path(tmp) / 'old.tar', Path(tmp) / 'new.tar'
            with tarfile.open(old, 'w') as archive:
                entry = tarfile.TarInfo(stage.PATH)
                entry.size = len(self.old)
                archive.addfile(entry, BytesIO(self.old))
            with self.assertRaisesRegex(ValueError, 'Missing TAR entry'):
                stage.stage_system(old, new)
            self.assertFalse(new.exists())

    def test_published_baseline(self):
        self.assertEqual(preflight.baseline()[0]['system'], stage.IMAGE)
        for key in ('REPORT', 'SYSTEM_REPORT'):
            with patch.object(preflight, key, '0' * 64), self.assertRaises(ValueError):
                preflight.baseline()

    def test_trial_report(self):
        pin = {'bytes': 100, 'sha256': 'a' * 64}
        with TemporaryDirectory() as tmp, patch.object(preflight, 'WORK', Path(tmp)), \
                patch.object(preflight, 'baseline', side_effect=lambda: ({}, {'system_a': pin}, 'r49-sim')):
            path = Path(tmp) / 'r50-tree-trial/system-verification.json'
            path.parent.mkdir()
            valid = preflight.expected_report(pin, True)
            for bad in (preflight.expected_report(pin, False), valid | {'mounted_readback': 1},
                        valid | {'payload_sha256': {}}, valid | {'baseline': {}}, valid | {'sha256': ''}):
                path.write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    build_dsu.r50_inputs()
            path.write_text(json.dumps(valid))
            images, _, name = build_dsu.r50_inputs()
            self.assertEqual(images['system'], path.with_name('system.img'))
            self.assertIn('-r50-tree-', name)

    def test_preflight_when_present(self):
        path = stage.WORK / 'r50-tree-preflight/system.img'
        if path.is_file():
            self.assertEqual(inspect_marble_version.identify(path), stage.RELEASE)
            report = json.loads(path.with_name('preflight.json').read_bytes())
            self.assertEqual(report, preflight.expected_report(preflight.baseline()[1]['system_a'], False))
            stage.check_payloads(path)
