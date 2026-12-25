"""r55 之后的双击与档位同步组合，独立预检。"""
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import preflight_touch_sync as stage
from verify_dsu_r18 import verify_paths


class TouchSyncTests(unittest.TestCase):
    def test_release_pins(self):
        self.assertEqual(stage.baseline()[0]['system'], stage.IMAGE)
        for key in ('REPORT', 'SYSTEM_REPORT'):
            with patch.object(stage, key, '0' * 64), self.assertRaises(ValueError):
                stage.baseline()
        with self.assertRaises(ValueError): stage.system_plan('r55-recovery')
        with TemporaryDirectory() as root:
            with self.assertRaises(FileExistsError): stage.preflight(Path(root))
        self.assertEqual(set(stage.system_plan()[0]),
                         {'system/framework/services-magic.jar', 'system/bin/marble_refresh_sync.sh'})

    def test_combined_payload(self):
        paths = (stage.gesture.PATH, stage.bounds.PATH)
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
                    entry.mode = 0o755 if path == stage.bounds.PATH else 0o644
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
