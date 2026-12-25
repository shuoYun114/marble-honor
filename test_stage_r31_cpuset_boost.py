"""Verify the r31 cpuset changes against the pinned vendor init scripts."""

from hashlib import sha256
import unittest
from unittest.mock import patch

import stage_r31_cpuset_boost as stage

INIT = b'on init\n'
MKDIR = b'    mkdir /dev/cpuset/foreground/boost\n'
ROOT_CPUS = b'    copy /dev/cpuset/cpus /dev/cpuset/foreground/boost/cpus\n'
ROOT_MEMS = b'    copy /dev/cpuset/mems /dev/cpuset/foreground/boost/mems\n'
PARENT_CPUS = b'    copy /dev/cpuset/foreground/cpus /dev/cpuset/foreground/boost/cpus\n'
PARENT_MEMS = b'    copy /dev/cpuset/foreground/mems /dev/cpuset/foreground/boost/mems\n'
BOOT = b'on property:sys.boot_completed=1\n'
PARENT_WRITE = b'    write /dev/cpuset/foreground/cpus 1-7\n'
CHILD_WRITE = b'    write /dev/cpuset/foreground/boost/cpus 1-7\n'
HIGH_FG = b'    copy /dev/cpuset/foreground/cpus /dev/cpuset/high-fg/cpus\n'
LOW_FG = b'    copy /dev/cpuset/foreground/cpus /dev/cpuset/low-fg/cpus\n'
LOW_BG = b'    copy /dev/cpuset/background/cpus /dev/cpuset/low-bg/cpus\n'
BOOTC = b'    exec_background u:r:init:s0 root shell -- /vendor/bin/init.oddo.sh "bootc"\n'


class CpusetBoostStageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.target = stage.TARGET_SOURCE.read_bytes()
        cls.oddo = stage.ODDO_SOURCE.read_bytes()

    def test_target_inherits_immediate_parent_and_preserves_other_bytes(self):
        candidate = stage.patch_init_target(self.target)
        before, after = self.target.split(MKDIR + ROOT_CPUS + ROOT_MEMS)
        self.assertEqual(candidate, before + MKDIR + PARENT_CPUS + PARENT_MEMS + after)
        self.assertTrue(before.rsplit(b'\non ', 1)[1].startswith(INIT.removeprefix(b'on ')))
        self.assertEqual(stage.TARGET_SETUP_AFTER, (MKDIR, PARENT_CPUS, PARENT_MEMS))
        self.assertEqual(sha256(candidate).hexdigest(), stage.TARGET_PATCHED_SHA256)

    def test_boot_narrows_child_then_parent_before_existing_snapshots(self):
        candidate = stage.patch_init_oddo(self.oddo)
        before, after = self.oddo.split(PARENT_WRITE)
        self.assertEqual(candidate, before + CHILD_WRITE + PARENT_WRITE + after)
        boot_action = candidate.split(BOOT)[1].split(b'\non ', 1)[0]
        self.assertIn(CHILD_WRITE + PARENT_WRITE, boot_action)
        self.assertLess(boot_action.index(PARENT_WRITE), boot_action.index(HIGH_FG))
        self.assertIn(HIGH_FG + LOW_FG + LOW_BG + BOOTC, boot_action)
        self.assertEqual(stage.BOOST_BOOT_WRITE, CHILD_WRITE)
        self.assertEqual(stage.FOREGROUND_BOOT_WRITE, PARENT_WRITE)
        self.assertEqual(stage.SNAPSHOT_COPIES, (HIGH_FG, LOW_FG, LOW_BG))
        self.assertEqual(sha256(candidate).hexdigest(), stage.ODDO_PATCHED_SHA256)

    def test_rejects_unpinned_and_already_patched_inputs(self):
        for transform, source in ((stage.patch_init_target, self.target), (stage.patch_init_oddo, self.oddo)):
            with self.subTest(transform=transform.__name__):
                for invalid in (source + b'\n', transform(source)):
                    with self.assertRaisesRegex(ValueError, 'SHA-256'):
                        transform(invalid)

    def test_rejects_drift_in_target_setup_even_if_re_pinned(self):
        changes = {
            'wrong action': (INIT, b'on boot\n'),
            'missing mkdir': (MKDIR, b''),
            'drifted source': (ROOT_MEMS, ROOT_MEMS.replace(b'/cpuset/mems', b'/cpuset/top-app/mems')),
            'reordered copies': (ROOT_CPUS + ROOT_MEMS, ROOT_MEMS + ROOT_CPUS),
            'duplicate cpus copy': (ROOT_CPUS, ROOT_CPUS * 2),
        }
        for scenario, (old, new) in changes.items():
            with self.subTest(scenario=scenario):
                candidate = self.target.replace(old, new, 1)
                with patch.object(stage, 'TARGET_SHA256', sha256(candidate).hexdigest()):
                    with self.assertRaisesRegex(ValueError, 'ordered cpuset block under on init'):
                        stage.patch_init_target(candidate)

    def test_rejects_drift_in_boot_action_even_if_re_pinned(self):
        changes = {
            'conditional action': (BOOT, BOOT.rstrip(b'\n') + b' && property:vendor.example=1\n'),
            'wrong action': (PARENT_WRITE, b'on boot\n' + PARENT_WRITE),
            'duplicate parent write': (PARENT_WRITE, PARENT_WRITE * 2),
            'parent mask drift': (PARENT_WRITE, PARENT_WRITE.replace(b'1-7', b'0-7')),
            'snapshot missing': (HIGH_FG, b''),
            'snapshot order changed': (HIGH_FG + LOW_FG, LOW_FG + HIGH_FG),
            'snapshot moved before parent write': (PARENT_WRITE, HIGH_FG + PARENT_WRITE),
            'duplicate child write': (PARENT_WRITE, CHILD_WRITE + PARENT_WRITE),
        }
        for scenario, (old, new) in changes.items():
            with self.subTest(scenario=scenario):
                candidate = self.oddo.replace(old, new, 1)
                with patch.object(stage, 'ODDO_SHA256', sha256(candidate).hexdigest()):
                    with self.assertRaisesRegex(ValueError, 'ordered cpuset block|existing boost boot write'):
                        stage.patch_init_oddo(candidate)


if __name__ == '__main__':
    unittest.main()
