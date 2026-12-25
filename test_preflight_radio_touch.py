"""从 r58 的三个 JAR 和两份校验树验证组合归档、回读与拒绝混用。"""
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import preflight_radio_touch as stage
from verify_dsu_r18 import verify_paths


class CombinedTests(TestCase):
    def test_version_and_paths(self):
        with self.assertRaises(ValueError):
            stage.system_plan('r58-background')
        transforms, pins = stage.system_plan()
        self.assertEqual(set(transforms), set(pins))
        self.assertEqual(set(pins), {'system/framework/' + name for name in (
            'services.jar', 'services.jar.fsv_meta', 'services-magic.jar',
            'telephony-common.jar', 'telephony-common.jar.fsv_meta')})

    def test_combined_archive(self):
        for release in (stage.RELEASE, stage.MAPPING_RELEASE):
            with self.subTest(release=release):
                self.check_archive(release)

    def check_archive(self, release):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            original, updated = root / 'original.tar', root / 'updated.tar'
            before, after = root / 'before', root / 'after'
            pins = stage.system_plan(release)[1]
            with tarfile.open(original, 'x') as archive:
                for name in ('.', './system', './system/framework'):
                    info = tarfile.TarInfo(name)
                    info.type = tarfile.DIRTYPE
                    info.mode = 0o755
                    archive.addfile(info)
                for name in pins:
                    data = stage.read(stage.IMAGE, name)
                    info = tarfile.TarInfo('./' + name)
                    info.size = len(data)
                    archive.addfile(info, BytesIO(data))
            stage.stage_system(original, updated, release=release)
            for existing in (original, updated):
                with self.assertRaises(FileExistsError):
                    stage.stage_system(original, existing, release=release)
            for src, dest in ((original, before), (updated, after)):
                with tarfile.open(src) as archive:
                    archive.extractall(dest, filter='data')
            report = verify_paths('system', before, after, release)
            self.assertEqual(report['payload_sha256'], pins)
            self.assertEqual(report['modified_paths'], sorted(pins))
            self.assertFalse(report['added_paths'])
            with mock.patch.object(stage, 'read', side_effect=lambda image, path: (image / path).read_bytes()):
                stage.check_payloads(after, release=release)
                other = stage.RELEASE if release == stage.MAPPING_RELEASE else stage.MAPPING_RELEASE
                with self.assertRaises(ValueError):
                    stage.check_payloads(after, release=other)
                for name in pins:
                    with self.subTest(name=name):
                        file = after / name
                        saved = file.read_bytes()
                        file.write_bytes((before / name).read_bytes())
                        with self.assertRaises(ValueError):
                            stage.check_payloads(after, release=release)
                        file.write_bytes(saved)
