"""缩小预检输入，在各阶段检查仍占盘的临时文件与基线保护。"""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import preflight_r46 as flight


class SpaceTests(TestCase):
    def test_release_consumed_inputs_before_formatting(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = root / 'release.img'
            image.write_bytes(b'release')
            pin = dict(bytes=7, sha256=hashlib.sha256(b'release').hexdigest())
            dest = root / 'published'
            build_root = root / 'scratch'
            build_root.mkdir()
            seen = []

            def repack(source, before, archive):
                self.assertNotEqual(source, image)
                self.assertEqual(source.read_bytes(), image.read_bytes())
                before.mkdir()
                archive.write_bytes(b'original tar')
                return range(34035)

            def stage(source, candidate):
                self.assertEqual(source.read_bytes(), b'original tar')
                candidate.write_bytes(b'candidate tar')
                seen.append('stage')

            def format_image(cmd, check):
                self.assertEqual(cmd[0], 'mkfs.erofs')
                self.assertTrue(check)
                self.assertEqual(cmd[-1].read_bytes(), b'candidate tar')
                self.assertEqual(image.read_bytes(), b'release')
                self.assertTrue((build_root/'before').is_dir())
                stale = [p.name for p in build_root.rglob('*') if p.is_file() and p != cmd[-1]]
                self.assertEqual(stale, [], '压缩时仍保留已消费的基线副本或原始归档')
                seen.append('mkfs')
                raise OSError('synthetic failure')

            with mock.patch.object(flight, 'repack', repack), mock.patch.object(flight.subprocess, 'run', format_image):
                with self.assertRaisesRegex(OSError, 'synthetic failure'):
                    flight.preflight_system(build_root, dest, 'next', 'base', image, pin, stage, None)
            self.assertEqual(seen, ['stage', 'mkfs'])
            self.assertEqual(image.read_bytes(), b'release')
            self.assertFalse(dest.exists())
            self.assertEqual(list(build_root.iterdir()), [build_root/'before'])
