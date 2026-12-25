"""Verify the r28 donor payloads and staged tar records offline."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import stage_r28_camera_jni as camera

LIBRARIES = {
    'lib64/libcamera_algoup_jni.xiaomi.so': 'f0f010276dc3e37615041388e1fc63f7e967d5c8433babc63976ca68ce0291d4',
    'lib64/libmicampostproc_client.so': '54772dd2f471db479b86dbee43165a0561553e8de538e62106ddb5e97d01b93f',
    'lib64/vendor.xiaomi.hardware.campostproc@1.0.so': 'ba2796acf4dbb0a8cb3435051ce9165f4a35f80297786d9ef0a8df2e16428c03',
}
PUBLIC_LIST = 'etc/public.libraries-xiaomi.txt'
EXPECTED_LABELS = {
    **dict.fromkeys(LIBRARIES, 'u:object_r:system_lib_file:s0'),
    PUBLIC_LIST: 'u:object_r:system_file:s0',
}


class CameraJniStageTest(unittest.TestCase):
    def test_exact_pinned_payloads(self):
        payloads = camera.payloads()
        self.assertEqual(set(payloads), set(EXPECTED_LABELS))
        self.assertEqual(camera.LABELS, EXPECTED_LABELS)
        self.assertEqual(payloads[PUBLIC_LIST], b'libcamera_algoup_jni.xiaomi.so\n')
        for path, digest in LIBRARIES.items():
            with self.subTest(path=path):
                content = payloads[path]
                self.assertEqual(sha256(content).hexdigest(), digest)
                self.assertEqual(content[:7], b'\x7fELF\x02\x01\x01')  # ELF64 little-endian v1
                self.assertEqual(content[16:20], b'\x03\x00\xb7\x00')  # ET_DYN, EM_AARCH64
                self.assertIn(b'\x08\x00\x00\x00\x04\x00\x00\x00\x01\x00\x00\x00Android\x00', content)

    def test_rejects_modified_donor(self):
        with TemporaryDirectory() as temp:
            donor_dir = Path(temp)
            for path in LIBRARIES:
                donor = camera.DONOR_DIR / Path(path).name
                data = donor.read_bytes()
                if 'libmicampostproc_client' in path:
                    data += b'changed'
                (donor_dir / donor.name).write_bytes(data)
            with patch.object(camera, 'DONOR_DIR', donor_dir):
                with self.assertRaisesRegex(ValueError, r'libmicampostproc_client\.so: SHA-256'):
                    camera.payloads()

    def test_appends_only_requested_files_and_preserves_original_records(self):
        with TemporaryDirectory() as temp:
            source = Path(temp) / 'before.tar'
            destination = Path(temp) / 'after.tar'
            with tarfile.open(source, 'w', format=tarfile.PAX_FORMAT) as archive:
                for name in ('./etc', './lib64'):
                    directory = tarfile.TarInfo(name)
                    directory.type = tarfile.DIRTYPE
                    directory.mode = 0o755
                    archive.addfile(directory)
                original = tarfile.TarInfo('./etc/build.prop')
                content = b'ro.camera.aux.packagelist=com.hihonor.camera,com.android.camera\n'
                original.size = len(content)
                original.uid = 1000
                original.mode = 0o640
                original.pax_headers = {'mtime': '1533657660.125', 'SCHILY.xattr.user.test': 'original'}
                archive.addfile(original, BytesIO(content))
                symlink = tarfile.TarInfo('./etc/build-link')
                symlink.type = tarfile.SYMTYPE
                symlink.linkname = 'build.prop'
                archive.addfile(symlink)
                end = archive.offset
            before = source.read_bytes()

            camera.stage(source, destination)

            self.assertEqual(source.read_bytes(), before)
            self.assertEqual(destination.read_bytes()[:end], before[:end])
            with tarfile.open(destination, 'r:') as archive:
                members = archive.getmembers()
                self.assertEqual([member.name for member in members[:4]],
                                 ['./etc', './lib64', './etc/build.prop', './etc/build-link'])
                self.assertEqual(members[4].offset, end)
                self.assertCountEqual([member.name for member in members[4:]],
                                      [f'./{path}' for path in EXPECTED_LABELS])
                expected = camera.payloads()
                for member in members[4:]:
                    path = member.name.removeprefix('./')
                    with self.subTest(path=path):
                        self.assertEqual(member.type, tarfile.REGTYPE)
                        self.assertEqual((member.uid, member.gid, member.mode, member.mtime),
                                         (0, 0, 0o644, 1533657660))
                        self.assertEqual(member.pax_headers, {
                            'RHT.security.selinux': EXPECTED_LABELS[path],
                            'SCHILY.xattr.security.selinux': EXPECTED_LABELS[path],
                        })
                        with archive.extractfile(member) as stream:
                            self.assertEqual(stream.read(), expected[path])

    def test_original_global_pax_does_not_override_new_metadata(self):
        with TemporaryDirectory() as temp:
            source = Path(temp) / 'before.tar'
            destination = Path(temp) / 'after.tar'
            headers = {'uid': '1000', 'gid': '1000', 'mtime': '0.5',
                       'SCHILY.xattr.security.selinux': 'u:object_r:original_file:s0'}
            with tarfile.open(source, 'w', format=tarfile.PAX_FORMAT, pax_headers=headers) as archive:
                archive.addfile(tarfile.TarInfo('./etc/original'))
                end = archive.offset
            camera.stage(source, destination)
            self.assertEqual(destination.read_bytes()[:end], source.read_bytes()[:end])
            with tarfile.open(destination, 'r:') as archive:
                original, *additions = archive.getmembers()
                self.assertEqual((original.uid, original.gid, original.mtime), (1000, 1000, 0.5))
                self.assertCountEqual([member.name for member in additions],
                                      [f'./{path}' for path in EXPECTED_LABELS])
                for member in additions:
                    with self.subTest(path=member.name):
                        self.assertEqual((member.uid, member.gid, member.mtime), (0, 0, 1533657660))
                        self.assertEqual(member.pax_headers['SCHILY.xattr.security.selinux'],
                                         EXPECTED_LABELS[member.name.removeprefix('./')])

    def test_rejects_existing_target_without_publishing(self):
        with TemporaryDirectory() as temp:
            source = Path(temp) / 'before.tar'
            destination = Path(temp) / 'after.tar'
            destination.write_bytes(b'previous output')
            for path in EXPECTED_LABELS:
                for name in (path, f'./{path}'):
                    with self.subTest(name=name):
                        with tarfile.open(source, 'w') as archive:
                            existing = tarfile.TarInfo(name)
                            existing.type = tarfile.SYMTYPE
                            existing.linkname = 'other'
                            archive.addfile(existing)
                        before = source.read_bytes()
                        with self.assertRaisesRegex(ValueError, 'already contains'):
                            camera.stage(source, destination)
                        self.assertEqual(source.read_bytes(), before)
                        self.assertEqual(destination.read_bytes(), b'previous output')

    def test_rejects_staging_over_source(self):
        with TemporaryDirectory() as temp:
            source = Path(temp) / 'before.tar'
            with tarfile.open(source, 'w'):
                pass
            before = source.read_bytes()
            with self.assertRaisesRegex(ValueError, 'paths must differ'):
                camera.stage(source, source)
            self.assertEqual(source.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
