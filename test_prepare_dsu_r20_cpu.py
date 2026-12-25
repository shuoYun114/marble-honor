"""Regression tests for the r20 system TAR staging."""
from contextlib import redirect_stderr
from io import BytesIO, StringIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest

import prepare_dsu_r20_cpu as staging

ANCHOR = b'    chmod 0664 /dev/cpuctl/camera-daemon/cgroup.procs'
CAMERA_SETUP = (
    b'    mkdir /dev/cpuctl/camera-daemon',
    b'    chown system system /dev/cpuctl/camera-daemon',
    b'    chown system system /dev/cpuctl/camera-daemon/tasks',
    b'    chown system system /dev/cpuctl/camera-daemon/cgroup.procs',
    b'    chmod 0664 /dev/cpuctl/camera-daemon/tasks',
    ANCHOR,
)
GROUPS = (b'graphics', b'high-fg', b'low-fg', b'low-bg', b'audio', b'boost', b'vip')


def expected_setup(ending=b'\n'):
    lines = []
    for group in GROUPS:
        path = b'/dev/cpuctl/' + group
        lines += [b'    mkdir ' + path,
                  b'    chown system system ' + path,
                  b'    chown system system ' + path + b'/tasks',
                  b'    chown system system ' + path + b'/cgroup.procs',
                  b'    chmod 0664 ' + path + b'/tasks',
                  b'    chmod 0664 ' + path + b'/cgroup.procs']
    return ending.join(lines) + ending


class PatchInitTest(unittest.TestCase):
    def test_adds_only_directories_and_membership_permissions(self):
        for ending in (b'\n', b'\r\n'):
            with self.subTest(ending=ending):
                before = ending.join((b'# preserve this byte: \xff', b'on init', *CAMERA_SETUP, b''))
                after = ending.join((b'', b'    mkdir /dev/blkio/background',
                                     b'    mkdir /dev/cpuset/graphics',
                                     b'    # mkdir /dev/cpuctl/graphics', b'on boot',
                                     b'    write /dev/cpuctl/background/cpu.shares 1024', b''))
                self.assertEqual(staging.patch_init(before + after), before + expected_setup(ending) + after)

    def test_keeps_anchor_as_a_separate_line_at_eof(self):
        before = b'on init\n' + b'\n'.join(CAMERA_SETUP)
        self.assertEqual(staging.patch_init(before), before + b'\n' + expected_setup())

    def test_rejects_missing_duplicate_or_wrong_anchor(self):
        anchor_line = ANCHOR + b'\n'
        fixtures = {
            'missing': b'on init\n',
            'wrong mode': b'on init\n' + anchor_line.replace(b'0664', b'0644'),
            'commented': b'on init\n    # ' + anchor_line,
            'duplicate elsewhere': b'on init\n' + anchor_line + b'on boot\n' + anchor_line,
            'wrong trigger': b'on init\non boot\n' + anchor_line,
            'conditional init': b'on init && property:test=1\n' + anchor_line,
            'continued conditional init': b'on init \\\n    && property:test=1\n' + anchor_line,
            'service section': b'on init\nservice test /system/bin/test\n' + anchor_line,
            'continued command': b'on init\n    write /example \\\n' + anchor_line,
        }
        for scenario, original in fixtures.items():
            with self.subTest(scenario=scenario):
                with self.assertRaisesRegex(ValueError, 'camera-daemon/cgroup.procs command under on init'):
                    staging.patch_init(original)

    def test_rejects_any_target_group_already_created(self):
        original = b'on init\n' + ANCHOR + b'\non boot\n'
        for group in GROUPS:
            with self.subTest(group=group):
                with self.assertRaisesRegex(ValueError, 'Cpuctl group already created'):
                    staging.patch_init(original + b'    mkdir /dev/cpuctl/' + group + b' 0755\n')

    def test_rejects_continued_mkdir_with_equivalent_path(self):
        original = (b'on init\n' + ANCHOR + b'\non boot\n'
                    b'    mkdir \\\n        "/dev//cpuctl/./graphics/" 0755\n')
        with self.assertRaisesRegex(ValueError, 'Cpuctl group already created'):
            staging.patch_init(original)


class SystemTarTest(unittest.TestCase):
    def test_defaults_use_r19_and_r20_system_tars(self):
        self.assertEqual(staging.SOURCE, staging.WORK / 'r19/system.tar')
        self.assertEqual(staging.DESTINATION, staging.WORK / 'r20/system.tar')

    def test_cli_stages_only_main_init_entry(self):
        init_path = './system/etc/init/hw/init.rc'
        other_path = './system/etc/task_profiles.json'
        original = b'on init\n' + b'\n'.join(CAMERA_SETUP) + b'\n'
        profiles = b'{"Profiles": []}\n'
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / 'r19/system.tar'
            output = Path(tmp) / 'r20/system.tar'
            source.parent.mkdir()
            with tarfile.open(source, 'w', format=tarfile.PAX_FORMAT) as archive:
                for name, data in ((init_path, original), (other_path, profiles)):
                    item = tarfile.TarInfo(name)
                    item.size = len(data)
                    item.mode = 0o640
                    item.uid = 123
                    item.gid = 456
                    item.mtime = 1000
                    item.pax_headers = {'SCHILY.xattr.user.test': 'retained'}
                    archive.addfile(item, BytesIO(data))
            source_bytes = source.read_bytes()
            staging.main(['--source', str(source), '--output', str(output)])

            self.assertEqual(source.read_bytes(), source_bytes)
            with tarfile.open(output) as archive:
                self.assertEqual(archive.getnames(), [init_path, other_path])
                self.assertEqual(archive.extractfile(init_path).read(), original + expected_setup())
                self.assertEqual(archive.extractfile(other_path).read(), profiles)
                for item in archive.getmembers():
                    self.assertEqual((item.mode, item.uid, item.gid, item.mtime), (0o640, 123, 456, 1000))
                    self.assertEqual(item.pax_headers, {'SCHILY.xattr.user.test': 'retained'})

    def test_cli_rejects_using_the_source_as_output(self):
        with redirect_stderr(StringIO()) as stderr, self.assertRaises(SystemExit) as raised:
            staging.main(['--source', 'system.tar', '--output', './system.tar'])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn('Output TAR path must differ', stderr.getvalue())


if __name__ == '__main__':
    unittest.main()
