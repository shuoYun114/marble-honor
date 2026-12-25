"""Exercise the local ZIP headers read by the DSU streaming installer."""
from hashlib import sha256
from io import BytesIO
import json
import multiprocessing
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from build_dsu import IMAGES, LOCAL_HEADER, build_or_verify, check_archive, r33_baseline


def make_archive(force_zip64=False):
    stream = BytesIO()
    image = bytearray(4096)
    image[1024:1028] = bytes.fromhex('e2e1f5e0')
    image[1036] = 12
    partition = {'bytes': len(image), 'sha256': sha256(image).hexdigest()}
    with ZipFile(stream, 'w') as archive:
        for name in IMAGES:
            with archive.open(name + '.img', 'w', force_zip64=force_zip64) as member:
                member.write(image)
    return stream.getvalue(), {name + '_a': partition for name in IMAGES}


class DsuLocalHeaderTest(unittest.TestCase):
    def test_reads_stored_images_with_normal_and_zip64_headers(self):
        for zip64 in (False, True):
            with self.subTest(zip64=zip64):
                archive, partitions = make_archive(force_zip64=zip64)
                report = check_archive(BytesIO(archive), partitions)
                self.assertEqual(list(report), [name + '.img' for name in IMAGES])
                self.assertTrue(all(entry['bytes'] == 4096 for entry in report.values()))

    def test_rejects_bad_local_fields_with_intact_central_directory(self):
        archive, partitions = make_archive()
        for name, offset, fmt, value in (
            ('data descriptor flag', 6, '<H', 8),
            ('compression method', 8, '<H', 8),
            ('CRC', 14, '<I', 0),
            ('entry size', 22, '<I', 4095),
        ):
            with self.subTest(name=name):
                altered = bytearray(archive)
                struct.pack_into(fmt, altered, offset, value)
                with self.assertRaisesRegex(ValueError, 'Invalid DSU local ZIP header: system.img'):
                    check_archive(BytesIO(altered), partitions)

    def test_rejects_bad_local_zip64_sizes(self):
        archive, partitions = make_archive(force_zip64=True)
        altered = bytearray(archive)
        extra_offset = LOCAL_HEADER.size + len('system.img')
        struct.pack_into('<Q', altered, extra_offset + 4, 4095)
        with self.assertRaisesRegex(ValueError, 'Invalid DSU local ZIP header: system.img'):
            check_archive(BytesIO(altered), partitions)

    def test_rejects_bytes_before_first_local_header(self):
        archive, partitions = make_archive()
        with self.assertRaisesRegex(ValueError, 'Invalid DSU local ZIP header: system.img'):
            check_archive(BytesIO(b'prefix' + archive), partitions)


def hold_publisher_lock(directory, connection):
    import fcntl
    import os
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        connection.send(True)
        connection.recv()
    finally:
        os.close(fd)


class DsuBuildRetryTest(unittest.TestCase):
    def test_concurrent_publish_refused(self):
        fixture, partitions = make_archive()
        with TemporaryDirectory() as tmp, ZipFile(BytesIO(fixture)) as archive:
            root = Path(tmp)
            images = {name: root / f'{name}.img' for name in IMAGES}
            for path in images.values():
                path.write_bytes(archive.read(path.name))
            parent, child = multiprocessing.Pipe()
            process = multiprocessing.Process(target=hold_publisher_lock, args=(root, child))
            process.start()
            child.close()
            with parent:
                try:
                    self.assertTrue(parent.recv())
                    with self.assertRaises(BlockingIOError):
                        build_or_verify(root, False, images, partitions, 'parallel.zip')
                finally:
                    parent.send(True)
                    process.join()
            self.assertEqual(process.exitcode, 0)
            self.assertEqual(set(root.iterdir()), set(images.values()))

    def test_publish_interruption_and_existing_report(self):
        fixture, partitions = make_archive()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            images = {name: root / f'{name}.img' for name in IMAGES}
            with ZipFile(BytesIO(fixture)) as archive:
                for image in images.values():
                    image.write_bytes(archive.read(image.name))
            directory = root / 'DSU'
            directory.mkdir()
            output = directory / 'trial.zip'
            report = directory / 'trial.verification.json'
            replace = Path.replace

            def fail_report(source, dest):
                if dest == report:
                    raise OSError('report failed')
                return replace(source, dest)

            with patch.object(Path, 'replace', fail_report), self.assertRaisesRegex(OSError, 'report failed'):
                build_or_verify(directory, False, images, partitions, output.name)
            self.assertEqual(list(directory.iterdir()), [])

            def fail_zip(source, dest):
                if dest == output:
                    self.assertTrue(report.is_file())
                    raise OSError('zip failed')
                return replace(source, dest)

            with patch.object(Path, 'replace', fail_zip), self.assertRaisesRegex(OSError, 'zip failed'):
                build_or_verify(directory, False, images, partitions, output.name)
            self.assertEqual(list(directory.iterdir()), [])

            report.write_bytes(b'previous')
            with self.assertRaises(FileExistsError):
                build_or_verify(directory, False, images, partitions, output.name)
            self.assertEqual(report.read_bytes(), b'previous')
            self.assertFalse(output.exists())

    def test_trial_verify_requires_report(self):
        fixture, partitions = make_archive()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            name = 'test-trial.zip'
            (root / name).write_bytes(fixture)
            with self.assertRaises(FileNotFoundError):
                build_or_verify(root, True, {}, partitions, name)

    def test_failed_validation_cleans_staging_and_allows_retry(self):
        fixture, partitions = make_archive()
        with TemporaryDirectory() as workspace:
            root = Path(workspace)
            output = root / 'DSU'
            output.mkdir()
            images = {name: root / f'{name}.img' for name in IMAGES}
            with ZipFile(BytesIO(fixture)) as archive:
                for name, path in images.items():
                    path.write_bytes(archive.read(f'{name}.img'))
            name = 'test-dsu.zip'
            broken = {**partitions, 'system_a': {**partitions['system_a'], 'sha256': '0' * 64}}
            with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch: system.img'):
                build_or_verify(output, False, images, broken, name)
            self.assertEqual(list(output.iterdir()), [])

            build_or_verify(output, False, images, partitions, name)
            self.assertTrue((output / name).is_file())
            self.assertTrue((output / 'test-dsu.verification.json').is_file())
            build_or_verify(output, True, images, partitions, name)


class R33BaselineTest(unittest.TestCase):
    def test_rejects_local_pin_drift_and_rewritten_published_report(self):
        with TemporaryDirectory() as workspace:
            root = Path(workspace)
            archive = 'r31.zip'
            entries = {f'{part}.img': {'bytes': 4096, 'sha256': '0' * 64} for part in IMAGES}
            local_pins = {f'{part}_a': entries[f'{part}.img'].copy() for part in IMAGES}
            published = root / 'DSU' / 'r31.verification.json'
            published.parent.mkdir()
            data = json.dumps({'entries': entries}).encode()
            published.write_bytes(data)
            inputs = ({}, local_pins, archive)
            with patch('build_dsu.ROOT', root), patch('build_dsu.r31_inputs', return_value=inputs), \
                    patch('build_dsu.R31_PUBLISHED_REPORT_SHA256', sha256(data).hexdigest()):
                self.assertEqual(r33_baseline(), inputs)
                local_pins['vendor_a']['sha256'] = '1' * 64
                with self.assertRaisesRegex(ValueError, 'local r31 vendor pin differs'):
                    r33_baseline()
                entries['vendor.img']['sha256'] = '1' * 64
                published.write_text(json.dumps({'entries': entries}))
                with self.assertRaisesRegex(ValueError, 'published r31 verification report.*pin'):
                    r33_baseline()


if __name__ == '__main__':
    unittest.main()
