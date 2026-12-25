"""Regression tests for the r17 init cleanup against the retained Honor input."""
import json
import unittest

from prepare_dsu_r11_system import migrate_profiles
from prepare_dsu_r17_system import (
    CGROUPS_PATH, INIT_PATH, LEGACY_INIT_COMMANDS, PROFILE_PATH, ROOT, patch_init,
    verify_cgroups, verify_task_profiles,
)


REFERENCE_INIT = ROOT / 'work/dsu/scheduling-reference/honor-system' / INIT_PATH
FREEZER = b'chmod 0664 /dev/freezer/cgroup.procs'
IO_PRIORITY = b'write /dev/blkio/background/blkio.prio.class restrict-to-be'
ANCHOR = b'    chmod 0664 /dev/blkio/background/cgroup.procs'


def expected_blkio_setup(ending):
    lines = []
    for group in (b'foreground', b'key-background', b'system-background', b'top-app'):
        path = b'/dev/blkio/' + group
        lines += [b'    mkdir ' + path, b'    chown system system ' + path,
                  b'    chown system system ' + path + b'/tasks',
                  b'    chmod 0664 ' + path + b'/tasks',
                  b'    chown system system ' + path + b'/cgroup.procs',
                  b'    chmod 0664 ' + path + b'/cgroup.procs']
    return ending.join(lines) + ending


class InitCleanupTest(unittest.TestCase):
    def test_only_expected_lines_change_in_the_retained_honor_init(self):
        original = REFERENCE_INIT.read_bytes()
        expected = original
        for command in (FREEZER, IO_PRIORITY):
            matching_lines = [line for line in original.splitlines(keepends=True)
                              if line.strip() == command]
            self.assertEqual(len(matching_lines), 1)
            expected = expected.replace(matching_lines[0], b'', 1)

        self.assertEqual(LEGACY_INIT_COMMANDS, (FREEZER, IO_PRIORITY))
        anchor_line, = (line for line in original.splitlines(keepends=True) if line.rstrip(b'\r\n') == ANCHOR)
        ending = anchor_line[len(ANCHOR):]
        expected = expected.replace(anchor_line, anchor_line + expected_blkio_setup(ending), 1)
        self.assertEqual(patch_init(original), expected)

    def test_preserves_unrelated_lines_and_crlf(self):
        original = (b'on init\r\n'
                    b'    write /dev/blkio/background/blkio.weight 200\r\n'
                    b'    # ' + FREEZER + b'\r\n'
                    b'    ' + FREEZER + b'\r\n'
                    b'    ' + IO_PRIORITY + b'\r\n' + ANCHOR + b'\r\n'
                    b'on boot\r\n'
                    b'    write /dev/blkio/background/blkio.bfq.weight 10\r\n')
        expected = (b'on init\r\n'
                    b'    write /dev/blkio/background/blkio.weight 200\r\n'
                    b'    # ' + FREEZER + b'\r\n' + ANCHOR + b'\r\n'
                    + expected_blkio_setup(b'\r\n') + b'on boot\r\n'
                    b'    write /dev/blkio/background/blkio.bfq.weight 10\r\n')
        self.assertEqual(patch_init(original), expected)

    def test_rejects_missing_duplicate_or_misplaced_command(self):
        prefix = b'on init\n' + ANCHOR + b'\n    ' + FREEZER + b'\n'
        priority_line = b'    ' + IO_PRIORITY + b'\n'
        fixtures = {
            'missing': prefix,
            'duplicate': prefix + priority_line * 2,
            'different action': prefix + b'on boot\n' + priority_line,
            'conditional action': prefix + b'on init && property:foo=bar\n' + priority_line,
            'continued command': prefix + b'    write /example \\\n' + priority_line,
        }
        for scenario, original in fixtures.items():
            with self.subTest(scenario=scenario):
                with self.assertRaisesRegex(ValueError, 'blkio.prio.class'):
                    patch_init(original)

    def test_rejects_preexisting_blkio_group_or_missing_insertion_point(self):
        original = REFERENCE_INIT.read_bytes()
        with self.assertRaisesRegex(ValueError, 'Block I/O group already created'):
            patch_init(original.replace(ANCHOR, b'    mkdir /dev/blkio/foreground\n' + ANCHOR))
        with self.assertRaisesRegex(ValueError, 'background/cgroup.procs'):
            patch_init(original.replace(ANCHOR, b''))


class BlockIoProfileTest(unittest.TestCase):
    def test_r11_profiles_match_the_r17_groups(self):
        reference = ROOT / 'work/dsu/scheduling-reference/honor-system' / PROFILE_PATH
        migrated = migrate_profiles(reference.read_bytes())
        verify_task_profiles(migrated)

        for scenario in ('missing', 'duplicate', 'wrong controller'):
            with self.subTest(scenario=scenario):
                profiles = json.loads(migrated)
                top_app = next(profile for profile in profiles['Profiles'] if profile['Name'] == 'BlkioTapp')
                if scenario == 'missing':
                    profiles['Profiles'].remove(top_app)
                elif scenario == 'duplicate':
                    profiles['Profiles'].append(top_app)
                else:
                    top_app['Actions'][0]['Params']['Controller'] = 'cpuset'
                with self.assertRaisesRegex(ValueError, 'BlkioTapp'):
                    verify_task_profiles(json.dumps(profiles))

    def test_requires_v1_blkio_at_the_expected_mountpoint(self):
        reference = ROOT / 'work/dsu/scheduling-reference/honor-system' / CGROUPS_PATH
        original = reference.read_bytes()
        verify_cgroups(original)
        for scenario in ('missing', 'relocated'):
            with self.subTest(scenario=scenario):
                config = json.loads(original)
                blkio = next(group for group in config['Cgroups'] if group['Controller'] == 'blkio')
                if scenario == 'missing':
                    config['Cgroups'].remove(blkio)
                else:
                    blkio['Path'] = '/dev/other'
                with self.assertRaisesRegex(ValueError, 'blkio mount'):
                    verify_cgroups(json.dumps(config))


if __name__ == '__main__':
    unittest.main()
