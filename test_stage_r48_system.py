"""复现 AGP 启动时未提供视图模糊属性的路径。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import preflight_r48
from prepare_dsu_r18 import WORK, AGP_PATH
import stage_r48_system as stage
from verify_dsu_r18 import verify_paths


IMAGE = WORK / 'r47-window-trial/system.img'


def payload(path):
    return subprocess.check_output(['dump.erofs', '--cat', '--path=/' + path, IMAGE])


@unittest.skipUnless(IMAGE.is_file() and shutil.which('dump.erofs'), '需 r47-window 镜像')
class BlurTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = payload(stage.PROP)
        cls.config = payload(AGP_PATH)

    def test_view_blur_before_agp(self):
        # HnViewBlurController.<clinit> 在 AGP 未写值时按 false 缓存。
        key = 'sf.hwui.viewBlurBackground'
        root = ET.fromstring(self.config)
        switches = root.findall(f'Params[@name="{key}"]/animation_param[@name="switch"]')
        self.assertEqual([node.get('value') for node in switches], ['1'])
        lines = stage.patch_blur(self.source).decode().splitlines()
        values = [line.split('=', 1)[1] for line in lines if line.startswith(key + '=')]
        self.assertEqual(values, [switches[0].get('value')])

    def test_only_view_blur_default(self):
        data = stage.patch_blur(self.source)
        self.assertEqual(sha256(self.config).hexdigest(), stage.AGP_SHA256)
        self.assertEqual(data.replace(b'sf.hwui.viewBlurBackground=1\n', b'', 1), self.source)
        self.assertEqual(sha256(data).hexdigest(), stage.TARGET)
        self.assertEqual(stage.system_plan()[1], {stage.PROP: stage.TARGET})
        self.assertNotIn(b'hn.uikit.debugblur', data)

    def test_reject_drift_and_reapplication(self):
        for bad in (self.source + b'\n', stage.patch_blur(self.source)):
            with self.assertRaises(ValueError):
                stage.patch_blur(bad)
        with self.assertRaises(ValueError):
            stage.stage_system(IMAGE, IMAGE)
        with self.assertRaises(ValueError):
            stage.system_plan('r47-window')

    def test_verified_baseline(self):
        images, _, name = preflight_r48.baseline()
        self.assertEqual(images['system'], IMAGE)
        self.assertIn('-r47-window-', name)
        for field in ('REPORT', 'SYSTEM_REPORT'):
            with patch.object(preflight_r48, field, '0' * 64), self.assertRaises(ValueError):
                preflight_r48.baseline()

    def test_archive_and_readback(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            old, new = root / 'before.tar', root / 'after.tar'
            with tarfile.open(old, 'w') as archive:
                dirs = {p for name in (stage.PROP, AGP_PATH) for p in Path(name).parents}
                for path in sorted(dirs):
                    info = tarfile.TarInfo(str(path))
                    info.type = tarfile.DIRTYPE
                    info.mode = 0o755
                    archive.addfile(info)
                for name, data in ((stage.PROP, self.source), (AGP_PATH, self.config)):
                    info = tarfile.TarInfo('./' + name)
                    info.size = len(data)
                    info.mode = 0o600 if name == stage.PROP else 0o644
                    archive.addfile(info, BytesIO(data))
            stage.stage_system(old, new)
            before, after = root / 'before', root / 'after'
            for path, dest in ((old, before), (new, after)):
                with tarfile.open(path) as archive:
                    archive.extractall(dest, filter='data')
            report = verify_paths('system', before, after, stage.RELEASE)
            self.assertEqual(report['modified_paths'], [stage.PROP])
            self.assertEqual(report['added_paths'], [])
            self.assertEqual((after / stage.PROP).stat().st_mode & 0o777, 0o600)
            (after / AGP_PATH).write_bytes(b'')
            with self.assertRaises(ValueError):
                verify_paths('system', before, after, stage.RELEASE)
