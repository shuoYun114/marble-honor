"""Exercise the r23 iAware command removals against the pinned r22 RC."""

from hashlib import sha256
import unittest
from unittest.mock import patch

import stage_r23_iaware as stage

# Inclusive, one-based ranges in the pinned RC. Comments and blank lines stay.
REMOVED_LINES = frozenset((*range(11, 16), *range(24, 36), *range(38, 42),
                           *range(43, 46), *range(47, 50), *range(51, 54),
                           *range(55, 58), *range(59, 62), *range(63, 66)))


class IAwareStageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = stage.INIT_SOURCE.read_bytes()

    def test_removes_exactly_the_legacy_command_lines(self):
        self.assertEqual(stage.INIT_PATH, 'etc/init/init.honor.iaware.a53.rc')
        self.assertEqual(sha256(self.source).hexdigest(),
                         '205bc312ffca9975a8e926273154127db20ec55cef5cee1ef46c8119928cfd0a')
        lines = self.source.splitlines(keepends=True)
        expected = b''.join(line for number, line in enumerate(lines, 1)
                            if number not in REMOVED_LINES)
        self.assertEqual(stage.patch_init(self.source), expected)

    def test_rejects_unpinned_and_already_patched_input(self):
        edited = self.source.replace(b'chmod 770', b'chmod 771', 1)
        for content in (edited, stage.patch_init(self.source)):
            with self.subTest(digest=sha256(content).hexdigest()):
                with self.assertRaisesRegex(ValueError, 'r22 .* SHA-256 .* does not match'):
                    stage.patch_init(content)

    def test_leaves_other_triggers_and_non_target_paths_alone(self):
        before = b'on boot\r\n    mkdir /dev/stune\r\non init\r\n'
        removed = b'    mount cgroup none /dev/iolimit iolimit\r\n'
        after = (b'    # mkdir /dev/stune\r\n'
                 b'    mkdir /dev/stune-next\r\n'
                 b'    write /dev/blkio/example /dev/iolimit\r\n'
                 b'on init && property:example=1\r\n'
                 b'    mkdir /dev/iolimit')
        content = before + removed + after
        with patch.object(stage, 'INIT_SHA256', sha256(content).hexdigest()):
            self.assertEqual(stage.patch_init(content), before + after)


if __name__ == '__main__':
    unittest.main()
