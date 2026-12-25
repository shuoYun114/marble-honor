"""r53 之后的组合预检，排除试验性电话框架。"""
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import preflight_display as stage
from verify_dsu_r18 import verify_paths


class DisplayTests(unittest.TestCase):
    def test_release_pins(self):
        self.assertEqual(stage.baseline()[0]['system'], stage.IMAGE)
        for key in ('REPORT', 'SYSTEM_REPORT'):
            with patch.object(stage, key, '0' * 64), self.assertRaises(ValueError):
                stage.baseline()
        for key in ('SOURCE', 'PATH'):
            with patch.object(stage.light, key, 'mismatch'), self.assertRaises(ValueError):
                stage.system_plan()
        with self.assertRaises(ValueError): stage.system_plan('r53-stability')
        self.assertEqual(set(stage.system_plan()[0]),
                         {'system/framework/services-magic.jar', 'system/bin/marble_refresh_sync.sh'})

    def test_combined_payload(self):
        paths = (stage.light.PATH, stage.sync.PATH)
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
