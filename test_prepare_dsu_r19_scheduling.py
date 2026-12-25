"""Regression tests for the r19 system TAR staging."""
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import prepare_dsu_r19_scheduling as staging

ANCHOR = b'    copy /dev/cpuset/mems /dev/cpuset/camera-daemon/mems'
PEERS = (
    (b'graphics', b'top-app'),
    (b'high-fg', b'foreground'),
    (b'low-fg', b'foreground'),
    (b'low-bg', b'background'),
    (b'audio', b'foreground'),
    (b'boost', b'top-app'),
    (b'vip', b'top-app'),
)


def expected_setup(ending):
    lines = []
    for group, peer in PEERS:
        path = b'/dev/cpuset/' + group
        source = b'/dev/cpuset/' + peer
        lines += [b'    mkdir ' + path,
                  b'    copy ' + source + b'/cpus ' + path + b'/cpus',
                  b'    copy ' + source + b'/mems ' + path + b'/mems',
                  b'    chown system system ' + path,
                  b'    chown system system ' + path + b'/tasks',
                  b'    chmod 0664 ' + path + b'/tasks',
                  b'    chown system system ' + path + b'/cgroup.procs',
                  b'    chmod 0664 ' + path + b'/cgroup.procs']
    return ending.join(lines) + ending


class PatchInitTest(unittest.TestCase):
    def test_adds_all_seven_groups_and_preserves_unrelated_bytes(self):
        for ending in (b'\n', b'\r\n'):
            with self.subTest(ending=ending):
                before = ending.join((b'# unrelated byte: \xff', b'on init',
                                      b'    mkdir /dev/cpuset/camera-daemon',
                                      b'    copy /dev/cpuset/cpus /dev/cpuset/camera-daemon/cpus',
                                      ANCHOR + b'\t ', b''))
                after = ending.join((b'    chown system system /dev/cpuset/camera-daemon',
                                     b'', b'on boot', b'    mkdir /dev/cpuset/key-background',
                                     b'    mkdir /dev/cpuset/foreground/boost',
                                     b'    # mkdir /dev/cpuset/graphics'))
                self.assertEqual(staging.patch_init(before + after), before + expected_setup(ending) + after)

    def test_rejects_missing_duplicate_or_misplaced_anchor(self):
        anchor_line = ANCHOR + b'\n'
        fixtures = {
            'missing': b'on init\n',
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
                with self.assertRaisesRegex(ValueError, 'camera-daemon/mems command under on init'):
                    staging.patch_init(original)

    def test_rejects_any_target_group_already_created(self):
        original = b'on init\n' + ANCHOR + b'\non boot\n'
        for group, _ in PEERS:
            with self.subTest(group=group):
                with self.assertRaisesRegex(ValueError, 'Cpuset group already created'):
                    staging.patch_init(original + b'    mkdir /dev/cpuset/' + group + b' 0755\n')

    def test_rejects_continued_mkdir_with_equivalent_path(self):
        original = (b'on init\n' + ANCHOR + b'\non boot\n'
                    b'    mkdir \\\n        "/dev//cpuset/./graphics/" 0755\n')
        with self.assertRaisesRegex(ValueError, 'Cpuset group already created'):
            staging.patch_init(original)


class SystemTarTest(unittest.TestCase):
    def test_stages_only_main_init_entry(self):
        init_path = './system/etc/init/hw/init.rc'
        other_path = './system/etc/init/hwrme.rc'
        original = b'on init\n' + ANCHOR + b'\n'
        hwrme = b'on init\n    chown root system /dev/cpuset/vip/cpus\n    chmod 0664 /dev/cpuset/vip/cpus\n'
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / 'r18/system.tar'
            destination = Path(tmp) / 'r19/system.tar'
            source.parent.mkdir()
            with tarfile.open(source, 'w', format=tarfile.PAX_FORMAT) as archive:
                for name, data in ((init_path, original), (other_path, hwrme)):
                    item = tarfile.TarInfo(name)
                    item.size = len(data)
                    item.mode = 0o640
                    item.uid = 123
                    item.gid = 456
                    item.mtime = 1000
                    item.pax_headers = {'SCHILY.xattr.user.test': 'retained'}
                    archive.addfile(item, BytesIO(data))
            source_bytes = source.read_bytes()
            with patch.multiple(staging, SOURCE=source, DESTINATION=destination):
                staging.main()

            self.assertEqual(source.read_bytes(), source_bytes)
            with tarfile.open(destination) as archive:
                self.assertEqual(archive.getnames(), [init_path, other_path])
                self.assertEqual(archive.extractfile(init_path).read(), original + expected_setup(b'\n'))
                self.assertEqual(archive.extractfile(other_path).read(), hwrme)
                for item in archive.getmembers():
                    self.assertEqual((item.mode, item.uid, item.gid, item.mtime), (0o640, 123, 456, 1000))
                    self.assertEqual(item.pax_headers, {'SCHILY.xattr.user.test': 'retained'})


if __name__ == '__main__':
    unittest.main()
