"""Verify the exact r34 keyboard init patch and its input guards."""

from hashlib import sha256
import unittest
from unittest.mock import patch

import stage_r34_virtual_keyboard as stage

SERVICE = b'service vendor.virtual_keyboard /system/bin/virtual_keyboard\r\n'
WRITEPID = b'    writepid /dev/cpuset/system/tasks\r\n'
TASK_PROFILE = b'    task_profiles ServiceCapacityLow\r\n'
# The final line of the r25 file has no newline.
SOURCE = (SERVICE
          + b'    interface aidl vendor.virtual_keyboard\r\n'
            b'    class late_start\r\n'
            b'    user system\r\n'
            b'    group uhid\r\n'
          + WRITEPID
          + b'    oneshot\r\n'
            b'    disabled # does not start with the core class')


class VirtualKeyboardStageTest(unittest.TestCase):
    def test_patches_only_the_legacy_line_in_the_pinned_r25_file(self):
        self.assertEqual(stage.INIT_PATH, 'system/etc/init/virtual_keyboard.rc')
        self.assertEqual(sha256(SOURCE).hexdigest(), stage.INIT_SHA256)
        before, after = SOURCE.split(WRITEPID)
        candidate = stage.patch_init(SOURCE)
        self.assertEqual(candidate, before + TASK_PROFILE + after)
        self.assertEqual(sha256(candidate).hexdigest(), stage.INIT_PATCHED_SHA256)

    def test_rejects_unpinned_input(self):
        for content in (SOURCE + b'\r\n', SOURCE.replace(b'\r\n', b'\n'),
                        SOURCE.replace(WRITEPID, TASK_PROFILE)):
            with self.subTest(content=content), self.assertRaisesRegex(ValueError, 'r25 .* SHA-256'):
                stage.patch_init(content)

    def test_rejects_missing_duplicate_or_misplaced_directive_even_if_repinned(self):
        for content, message in (
            (SOURCE.replace(WRITEPID, b''), 'exactly one legacy writepid'),
            (SOURCE.replace(WRITEPID, WRITEPID * 2), 'exactly one legacy writepid'),
            (SOURCE.replace(SERVICE, SERVICE * 2), 'unique service vendor.virtual_keyboard'),
            (SOURCE.replace(WRITEPID, b'\r\non init\r\n' + WRITEPID), 'unique service vendor.virtual_keyboard'),
            (SOURCE.replace(WRITEPID, b'\r\nservice other /bin/other\r\n' + WRITEPID),
             'unique service vendor.virtual_keyboard'),
        ):
            with self.subTest(content=content), patch.object(stage, 'INIT_SHA256', sha256(content).hexdigest()):
                with self.assertRaisesRegex(ValueError, message):
                    stage.patch_init(content)

    def test_rejects_output_drift_even_if_input_is_repinned(self):
        content = SOURCE.replace(b'group uhid', b'group system uhid')
        with patch.object(stage, 'INIT_SHA256', sha256(content).hexdigest()):
            with self.assertRaisesRegex(ValueError, 'r34 .* SHA-256'):
                stage.patch_init(content)


if __name__ == '__main__':
    unittest.main()
