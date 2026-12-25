"""Verify the byte-level r27 camera memory cgroup cleanup."""

from hashlib import sha256
import unittest
from unittest.mock import patch

import stage_r27_camera_memcg as stage

LEGACY_LINE = b'    write /dev/memcg/camera/provider/memory.soft_limit_in_bytes 36818038505472\n'


class CameraMemcgStageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = stage.INIT_SOURCE.read_bytes()

    def test_deletes_only_the_legacy_early_init_write(self):
        self.assertEqual(sha256(self.source).hexdigest(),
                         '23ea52a6814daaa934a57f5be0579f337540be15f28629c88cce98f4f6010a94')
        self.assertEqual(self.source.count(LEGACY_LINE), 1)
        before, after = self.source.split(LEGACY_LINE)
        self.assertTrue(before.endswith(b'\non early-init\n'
                                        b'    write /proc/sys/kernel/printk_devkmsg ratelimited\n'
                                        b'    export MEMTAG_OPTIONS off\n'))
        self.assertTrue(after.startswith(b'\non init\n'))
        self.assertEqual(stage.patch_init(self.source), before + after)

    def test_rejects_unpinned_input(self):
        for content in (self.source + b'\n', self.source.replace(LEGACY_LINE, b'')):
            with self.subTest(digest=sha256(content).hexdigest()), self.assertRaisesRegex(ValueError, 'SHA-256'):
                stage.patch_init(content)

    def test_rejects_missing_duplicate_or_misplaced_write(self):
        cases = (
            (self.source.replace(LEGACY_LINE, b''), 'exactly one'),
            (self.source.replace(LEGACY_LINE, LEGACY_LINE * 2), 'exactly one'),
            (self.source.replace(b'\non early-init\n', b'\non boot\n'), 'under on early-init'),
        )
        for content, error in cases:
            digest = sha256(content).hexdigest()
            with self.subTest(digest=digest), patch.object(stage, 'INIT_SHA256', digest):
                with self.assertRaisesRegex(ValueError, error):
                    stage.patch_init(content)


if __name__ == '__main__':
    unittest.main()
