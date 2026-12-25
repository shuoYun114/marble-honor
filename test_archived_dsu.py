"""r45 至 r49 的只读存档。用 ARCHIVED_DSU_VERIFY_IMAGES=1 另做约 38 GB 的全量复核。"""

from hashlib import sha256
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch
import zlib

import archived_dsu as archived
import build_dsu
import preflight_r48
import preflight_r49
import preflight_r50


PINS = {
    'r45': build_dsu.R45_PUBLISHED_REPORT_SHA256,
    'r46-compat': build_dsu.R46_COMPAT_REPORT_SHA256,
    'r47-window': preflight_r48.REPORT,
    'r48-blur': preflight_r49.REPORT,
    'r49-sim': preflight_r50.REPORT,
}
WORK = build_dsu.ROOT / 'work/dsu'
SOURCES = {'system': 'r45', 'system_ext': 'r28', 'product': 'r45', 'vendor': 'r45', 'odm': 'r43'}
READBACKS = {part: WORK / release / f'{part}-verification.json' for part, release in SOURCES.items()}


class PublishedReportTests(unittest.TestCase):
    def test_exact_published_bytes_without_file_access(self):
        with patch.object(Path, 'open', side_effect=AssertionError), patch('builtins.open', side_effect=AssertionError):
            for release, pin in PINS.items():
                with self.subTest(release=release):
                    data = archived.published_report(release)
                    self.assertIsInstance(data, bytes)
                    self.assertEqual(sha256(data).hexdigest(), pin)
                    entries = json.loads(data)['entries']
                    self.assertEqual(list(entries), [part + '.img' for part in build_dsu.IMAGES])

    def test_unknown_release(self):
        for release in ('r16', 'r44', 'r46', 'r49-touch', 'r50-tree', '../r45', ''):
            with self.subTest(release=release), self.assertRaises(ValueError):
                archived.published_report(release)

    def test_even_one_extra_space_fails_the_final_pin(self):
        dumps = json.dumps
        with patch.object(json, 'dumps', side_effect=lambda *a, **kw: dumps(*a, **kw) + ' '):
            for release in PINS:
                with self.subTest(release=release), self.assertRaisesRegex(ValueError, 'SHA-256'):
                    archived.published_report(release)

    @unittest.skipUnless(os.environ.get('ARCHIVED_DSU_VERIFY_IMAGES') == '1', '按需全量散列五份 system.img')
    def test_whole_images_and_shared_partitions(self):
        current, = (build_dsu.ROOT / 'linux-dsu/DSU').glob('*r56*.verification.json')
        shared = json.loads(current.read_bytes())['entries']
        del shared['system.img']
        for release in PINS:
            with self.subTest(release=release):
                entries = json.loads(archived.published_report(release))['entries']
                system = entries.pop('system.img')
                self.assertEqual(entries, shared)
                folder = 'r45' if release == 'r45' else release + '-trial'
                digest = sha256()
                size = crc = 0
                with (WORK / folder / 'system.img').open('rb') as image:
                    while chunk := image.read(8 << 20):
                        size += len(chunk)
                        digest.update(chunk)
                        crc = zlib.crc32(chunk, crc)
                self.assertEqual(system, dict(bytes=size, sha256=digest.hexdigest(), crc32=f'{crc:08x}'))


@unittest.skipUnless(all(path.is_file() for path in READBACKS.values()), '需 r45 所用五份分区回读报告')
class R45InputTests(unittest.TestCase):
    def test_original_images_and_complete_readbacks(self):
        images, verified, name = archived.r45_inputs()
        report = json.loads(archived.published_report('r45'))
        self.assertEqual(name, report['archive'])
        self.assertEqual(list(images), list(build_dsu.IMAGES))
        self.assertEqual(set(verified), {part + '_a' for part in SOURCES})
        for part, path in READBACKS.items():
            with self.subTest(partition=part):
                self.assertEqual(images[part], path.with_name(part + '.img'))
                local = verified[part + '_a']
                self.assertEqual(local, json.loads(path.read_bytes()))
                for key in ('bytes', 'sha256'):
                    self.assertEqual(local[key], report['entries'][part + '.img'][key])

    def test_all_raw_readback_pins(self):
        original = Path.read_bytes
        for part, path in READBACKS.items():
            def read(current):
                return original(current) + (b' ' if current == path else b'')

            with self.subTest(partition=part), patch.object(Path, 'read_bytes', read), \
                    self.assertRaisesRegex(ValueError, 'SHA-256'):
                archived.r45_inputs()

    def test_missing_readback_cannot_be_filled_from_archive(self):
        with patch.object(Path, 'read_bytes', side_effect=FileNotFoundError), self.assertRaises(FileNotFoundError):
            archived.r45_inputs()

    def test_each_local_pin_must_also_match_the_published_entry(self):
        for part in SOURCES:
            for key, value in (('bytes', 1), ('sha256', '0' * 64)):
                report = json.loads(archived.published_report('r45'))
                report['entries'][part + '.img'][key] = value
                with self.subTest(partition=part, key=key), \
                        patch.object(archived, 'published_report', return_value=json.dumps(report).encode()), \
                        self.assertRaisesRegex(ValueError, part):
                    archived.r45_inputs()
