"""验证 r45 vendor 分区的四项红外补丁及归档替换行为。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import stage_r45_vendor as rv

FC_ANCHOR = b'/dev/ir_spi                                      u:object_r:ir_spi_device:s0\n'
FC_ADDITION = b'/dev/lirc0                                       u:object_r:ir_spi_device:s0\n'
INIT_ANCHOR = b'    chmod 0660 /dev/ir_spi\n    chown system system /dev/ir_spi\n'
INIT_ADDITION = b'    chmod 0660 /dev/lirc0\n    chown system system /dev/lirc0\n'
UEVENTD_BASE = b'# Device permissions\n/dev/ir_spi 0660 system system\n'
UEVENTD_ADDITION = (
    b'\n# Marble physical IR transmitter (/dev/lirc0)\n'
    b'/dev/lirc0                                               0660    system  system\n'
)
IR_BASE = b'\x7fELFbaseline'
IR_PAYLOAD = b'\x7fELF' + b'\0' * (66808 - 4)

CONFIG_CASES = {
    rv.VENDOR_FC_PATH: (
        'VENDOR_FC', b'# Devices\n' + FC_ANCHOR + b'# Other devices\n',
        b'# Devices\n' + FC_ANCHOR + FC_ADDITION + b'# Other devices\n',
    ),
    rv.UEVENTD_RC_PATH: ('UEVENTD_RC', UEVENTD_BASE, UEVENTD_BASE + UEVENTD_ADDITION),
    rv.INIT_TARGET_RC_PATH: (
        'INIT_TARGET_RC', b'on boot\n' + INIT_ANCHOR + b'    start sensors\n',
        b'on boot\n' + INIT_ANCHOR + INIT_ADDITION + b'    start sensors\n',
    ),
}


def _fixture_pins(prefix, before, after):
    return {
        f'{prefix}_R44_SHA256': sha256(before).hexdigest(),
        f'{prefix}_R45_SHA256': sha256(after).hexdigest(),
    }


class StageR45VendorTest(unittest.TestCase):
    def test_patch_ir_service_replaces_binary(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / 'ir.elf'
            source.write_bytes(IR_PAYLOAD)
            with patch.multiple(rv, IR_BIN_SOURCE=source, **_fixture_pins('IR_BIN', IR_BASE, IR_PAYLOAD)):
                self.assertEqual(rv.patch_ir_service_r45(IR_BASE), IR_PAYLOAD)

    def test_patch_ir_service_rejects_bad_source(self):
        cases = (
            (IR_PAYLOAD[:-1], 'expected 66808 bytes'),
            (b'BAD!' + IR_PAYLOAD[4:], 'invalid ELF magic'),
            (IR_PAYLOAD[:-1] + b'\x01', 'r45 pin'),
        )
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / 'ir.elf'
            with patch.multiple(rv, IR_BIN_SOURCE=source, **_fixture_pins('IR_BIN', IR_BASE, IR_PAYLOAD)):
                with self.assertRaises(FileNotFoundError):
                    rv.patch_ir_service_r45(IR_BASE)
                for payload, error in cases:
                    with self.subTest(error=error):
                        source.write_bytes(payload)
                        with self.assertRaisesRegex(ValueError, error):
                            rv.patch_ir_service_r45(IR_BASE)

    def test_real_ir_source_matches_release_pin(self):
        payload = rv.IR_BIN_SOURCE.read_bytes()
        self.assertEqual(len(payload), 66808)
        self.assertTrue(payload.startswith(b'\x7fELF'))
        self.assertEqual(sha256(payload).hexdigest(), rv.IR_BIN_R45_SHA256)

    def test_transforms_reject_wrong_baseline_hash(self):
        for path, transform in rv.TRANSFORMS.items():
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'r44 pin'):
                transform(b'invalid baseline\n')

    def test_config_transforms_produce_exact_bytes(self):
        for path, (prefix, before, after) in CONFIG_CASES.items():
            with self.subTest(path=path), patch.multiple(rv, **_fixture_pins(prefix, before, after)):
                self.assertEqual(rv.TRANSFORMS[path](before), after)

    def test_config_transforms_reject_wrong_output_hash(self):
        for path, (prefix, before, _) in CONFIG_CASES.items():
            with self.subTest(path=path), patch.multiple(rv, **_fixture_pins(prefix, before, before)):
                with self.assertRaisesRegex(ValueError, 'r45 pin'):
                    rv.TRANSFORMS[path](before)

    def test_config_transforms_reject_existing_lirc0(self):
        for path, (prefix, _, after) in CONFIG_CASES.items():
            with self.subTest(path=path), patch.multiple(rv, **_fixture_pins(prefix, after, after)):
                with self.assertRaisesRegex(ValueError, 'already contains /dev/lirc0'):
                    rv.TRANSFORMS[path](after)

    def test_anchored_transforms_reject_missing_or_duplicate_anchor(self):
        for path, anchor in ((rv.VENDOR_FC_PATH, FC_ANCHOR), (rv.INIT_TARGET_RC_PATH, INIT_ANCHOR)):
            prefix = CONFIG_CASES[path][0]
            for count in (0, 2):
                before = b'# Header\n' + anchor * count
                with self.subTest(path=path, count=count), patch.multiple(rv, **_fixture_pins(prefix, before, before)):
                    with self.assertRaisesRegex(ValueError, f'expected exactly one anchor, found {count}'):
                        rv.TRANSFORMS[path](before)

    def test_ueventd_rejects_missing_final_newline(self):
        before = UEVENTD_BASE.rstrip(b'\n')
        with patch.object(rv, 'UEVENTD_RC_R44_SHA256', sha256(before).hexdigest()):
            with self.assertRaisesRegex(ValueError, 'missing final newline'):
                rv.patch_ueventd_rc_r45(before)

    def test_stage_vendor_replaces_only_four_entries_and_preserves_metadata(self):
        cases = {rv.IR_BIN_PATH: ('IR_BIN', IR_BASE, IR_PAYLOAD), **CONFIG_CASES}
        self.assertEqual(rv.TRANSFORMS.keys(), cases.keys())
        self.assertEqual(rv.EXPECTED_MODIFIED_SHA256, {
            path: getattr(rv, f'{prefix}_R45_SHA256') for path, (prefix, _, _) in cases.items()
        })
        for digest in rv.EXPECTED_MODIFIED_SHA256.values():
            self.assertRegex(digest, r'\A[0-9a-f]{64}\Z')
        baseline = {path: before for path, (_, before, _) in cases.items()}
        expected = {path: after for path, (_, _, after) in cases.items()}
        baseline['etc/unchanged.rc'] = expected['etc/unchanged.rc'] = b'unchanged\n'
        pins = {}
        for prefix, before, after in cases.values():
            pins.update(_fixture_pins(prefix, before, after))

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, destination = root / 'before.tar', root / 'after.tar'
            elf = root / 'ir.elf'
            elf.write_bytes(IR_PAYLOAD)
            destination.write_bytes(b'previous archive')
            with tarfile.open(source, 'w', format=tarfile.PAX_FORMAT) as archive:
                for index, (path, payload) in enumerate(baseline.items()):
                    member = tarfile.TarInfo(f'./{path}')
                    member.size = len(payload)
                    member.mode = 0o751 if path == rv.IR_BIN_PATH else 0o640
                    member.uid, member.gid = 1000 + index, 2000 + index
                    member.mtime = 32 + index
                    member.pax_headers = {'SCHILY.xattr.security.selinux': f'u:object_r:vendor_test_{index}:s0'}
                    archive.addfile(member, BytesIO(payload))

            with patch.multiple(rv, IR_BIN_SOURCE=elf, **pins):
                rv.stage_vendor(source, destination)

            with tarfile.open(source) as old, tarfile.open(destination) as new:
                original, staged = old.getmembers(), new.getmembers()
                self.assertEqual([m.name for m in original], [m.name for m in staged])
                for before, after in zip(original, staged):
                    path = before.name.removeprefix('./')
                    with self.subTest(path=path):
                        self.assertEqual(old.extractfile(before).read(), baseline[path])
                        self.assertEqual(new.extractfile(after).read(), expected[path])
                        for field in ('mode', 'uid', 'gid', 'mtime', 'pax_headers'):
                            self.assertEqual(getattr(before, field), getattr(after, field), field)

    def test_stage_vendor_keeps_destination_on_missing_entry(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, destination = root / 'before.tar', root / 'after.tar'
            with tarfile.open(source, 'w'):
                pass
            destination.write_bytes(b'previous archive')
            with self.assertRaisesRegex(ValueError, 'Missing TAR entry'):
                rv.stage_vendor(source, destination)
            self.assertEqual(destination.read_bytes(), b'previous archive')
            self.assertCountEqual(root.iterdir(), (source, destination))


if __name__ == '__main__':
    unittest.main()
