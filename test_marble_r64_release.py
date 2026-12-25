"""Historical r64 retirement record and replay from retained read-only inputs."""
import json
from pathlib import Path
from unittest.mock import patch
import unittest

from build_marble_glass import digest
from inspect_marble_version import identify
from marble_image import Image
import marble_r64 as r64
import marble_r65 as r65
import marble_about_r64 as about64


class Release(unittest.TestCase):
    def test_retired_archive_record(self):
        archive = r64.OUT / r64.NAME
        report = json.loads(archive.with_suffix('.verification.json').read_text())
        self.assertEqual(report['archive_bytes'], 9594172062)
        self.assertEqual(report['sha256'], '19524dd5adb9372b450b4ab2e4fdbc3a9788698c15777115f7181369cfc97ab7')
        self.assertEqual(report['archive'], r64.NAME)
        if archive.exists():
            self.assertEqual(archive.stat().st_size, report['archive_bytes'])
            self.assertEqual(digest(archive), report['sha256'])
        evidence = (r64.ROOT / '.r64-evidence/r65/before-retire.log').read_text()
        self.assertIn('Ran 44 tests', evidence)
        self.assertIn('OK', evidence)

    def _r64_payloads(self, original_dump):
        base = Image(r64.BASE)
        payloads = {path: r64.system_payload(path, original_dump(base, path)) for path in r64.PINS}
        payloads['vendor/build.prop'] = r64.display_properties(
            original_dump(Image(r64.BASE, 'vendor'), 'build.prop'))
        payloads['product/' + about64.PATH] = about64.APK.read_bytes()
        return payloads

    def test_r64_identity_replayed_from_retained_base(self):
        original_dump = Image.dump
        payloads = self._r64_payloads(original_dump)

        def replay(image, path, option='--cat'):
            if image.path == r64.BASE / 'vendor.img' and path == 'build.prop':
                return payloads['vendor/build.prop']
            if image.path == r64.BASE / 'product.img' and path == about64.PATH:
                return payloads['product/' + about64.PATH]
            if path in payloads:
                return payloads[path]
            return original_dump(image, path, option)

        original_children = Image.children

        def replay_children(image, path):
            names = original_children(image, path)
            if image.path == r64.BASE / 'product.img' and path == 'overlay':
                return {'.', '..', Path(about64.PATH).name}
            return names

        with patch.object(Image, 'dump', replay), patch.object(Image, 'children', replay_children):
            self.assertEqual(identify(r64.BASE), r64.RELEASE)

    def test_r64_replay_rejects_mixed_worker(self):
        original_dump = Image.dump
        payloads = self._r64_payloads(original_dump)
        original = original_dump
        path = r64.SCRIPT

        def mixed(image, requested, option='--cat'):
            if image.path == r64.BASE / 'vendor.img' and requested == 'build.prop':
                return payloads['vendor/build.prop']
            if image.path == r64.BASE / 'product.img' and requested == about64.PATH:
                return payloads['product/' + about64.PATH]
            if requested == path:
                return original(image, requested, option)
            if requested in payloads:
                return payloads[requested]
            return original(image, requested, option)

        original_children = Image.children

        def replay_children(image, requested):
            names = original_children(image, requested)
            if image.path == r64.BASE / 'product.img' and requested == 'overlay':
                return {'.', '..', Path(about64.PATH).name}
            return names

        with patch.object(Image, 'dump', mixed), patch.object(Image, 'children', replay_children):
            with self.assertRaises(ValueError):
                identify(r64.BASE)

    def test_r65_readback_remains_current(self):
        current = r65.OUT / r65.NAME
        report = json.loads(current.with_suffix('.verification.json').read_text())
        self.assertEqual(identify(current), r65.RELEASE)
        self.assertEqual(digest(current), report['sha256'])
        self.assertEqual(current.stat().st_size, report['archive_bytes'])
        base = json.loads(r64.BASE_RECORD.read_text())
        self.assertEqual({name for name, entry in report['entries'].items()
                          if entry['sha256'] != base[name.removesuffix('.img') + '_a']['sha256']},
                         {'system.img', 'product.img', 'vendor.img'})


if __name__ == '__main__':
    unittest.main()
