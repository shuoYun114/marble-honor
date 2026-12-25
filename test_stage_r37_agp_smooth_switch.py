"""Check the exact move and libagp sibling layout for the r37 AGP XML."""

from hashlib import sha256
import json
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from stage_r25_panel_limit import AGP_SOURCE, patch_panel_limit
from stage_r36_agp_game_fps import patch_game_fps
import stage_r37_agp_smooth_switch as stage
from build_dsu import IMAGES, r37_inputs
from verify_dsu_r18 import verify_paths

_PREFIX = b'''<?xml version="1.0" encoding="UTF-8"?>
<Config>
<Params name="dynamic_fps_config" value="1">
    <!-- preserve \xe5\x88\xb7\xe6\x96\xb0 -->\x20\x20
'''
_SUFFIX = b'''    <Param name="untouched" value="1" />
</Params>
</Config>
'''
_ORIGINAL = b'''    <Param name="launcher_to_app_change_frep_delay_config" value="1">
    <Param name="support_stageLayer_blurSkip_switch" value="1"/>
    <Param name="support_smooth_display_mode_change_switch" value="1" frame="0"/>
      <config_param name="app_back_launcher" value="400" />
    </Param>
'''
_PATCHED = b'''    <Param name="support_smooth_display_mode_change_switch" value="1" frame="0"/>
    <Param name="launcher_to_app_change_frep_delay_config" value="1">
    <Param name="support_stageLayer_blurSkip_switch" value="1"/>
      <config_param name="app_back_launcher" value="400" />
    </Param>
'''
_SOURCE = _PREFIX + _ORIGINAL + _SUFFIX
_EXPECTED = _PREFIX + _PATCHED + _SUFFIX


class SmoothSwitchPatchTest(unittest.TestCase):
    def test_exact_move(self):
        with patch.multiple(stage, AGP_SHA256=sha256(_SOURCE).hexdigest(),
                            AGP_PATCHED_SHA256=sha256(_EXPECTED).hexdigest()):
            self.assertEqual(stage.patch_smooth_switch(_SOURCE), _EXPECTED)

    def test_rejects_unpinned_input_and_output(self):
        self.assertEqual(stage.AGP_SHA256, 'cda50b7e4e04ed2894566ee6885a70442a786fe13fa4c5c790cfeb3fe3e42c2d')
        with self.assertRaisesRegex(ValueError, 'r36 .* SHA-256'):
            stage.patch_smooth_switch(_SOURCE)
        with patch.multiple(stage, AGP_SHA256=sha256(_SOURCE).hexdigest(), AGP_PATCHED_SHA256='0' * 64):
            with self.assertRaisesRegex(ValueError, 'r37 .* SHA-256'):
                stage.patch_smooth_switch(_SOURCE)

    def test_rejects_nonexact_or_duplicate_block_even_if_repinned(self):
        cases = (
            _SOURCE.replace(b'frame="0"', b'frame="1"'),
            _SOURCE.replace(b'\n', b'\r\n'),
            _PREFIX + b' ' + _ORIGINAL + _SUFFIX,
            _PREFIX + _ORIGINAL * 2 + _SUFFIX,
        )
        for source in cases:
            with self.subTest(source=source), patch.object(stage, 'AGP_SHA256', sha256(source).hexdigest()):
                with self.assertRaisesRegex(ValueError, 'exactly one pinned launcher delay block'):
                    stage.patch_smooth_switch(source)

    def test_rejects_block_outside_dynamic_scope_even_if_repinned(self):
        source = _PREFIX + b'<Other>\n' + _ORIGINAL + b'</Other>\n' + _SUFFIX
        with patch.object(stage, 'AGP_SHA256', sha256(source).hexdigest()):
            with self.assertRaisesRegex(ValueError, 'switch inside the launcher delay'):
                stage.patch_smooth_switch(source)

    def test_rejects_exact_block_in_comment_even_if_repinned(self):
        source = _PREFIX + b'<!--\n' + _ORIGINAL + b'-->\n' + _ORIGINAL.replace(b'frame="0"', b'frame="1"') + _SUFFIX
        with patch.object(stage, 'AGP_SHA256', sha256(source).hexdigest()):
            with self.assertRaisesRegex(ValueError, 'switch immediately before the launcher delay'):
                stage.patch_smooth_switch(source)

    def test_shipped_xml(self):
        if not AGP_SOURCE.is_file():
            self.skipTest('r18 AGP fixture is unavailable')
        source = patch_game_fps(patch_panel_limit(AGP_SOURCE.read_bytes()))
        candidate = stage.patch_smooth_switch(source)
        self.assertEqual(candidate, source.replace(_ORIGINAL, _PATCHED, 1))
        dynamic = ET.fromstring(candidate).find('Params[@name="dynamic_fps_config"]')
        delay = dynamic.find('Param[@name="launcher_to_app_change_frep_delay_config"]')
        index = list(dynamic).index(delay)
        self.assertGreater(index, 0)
        self.assertEqual(dynamic[index - 1].attrib,
                         {'name': 'support_smooth_display_mode_change_switch', 'value': '1', 'frame': '0'})
        self.assertIsNone(delay.find('Param[@name="support_smooth_display_mode_change_switch"]'))


class SmoothSwitchReadbackTest(unittest.TestCase):
    def test_readback_rejects_unchanged_xml_and_unrelated_file(self):
        with TemporaryDirectory() as directory:
            before, after = (Path(directory) / name for name in ('before', 'after'))
            (before / stage.AGP_PATH).parent.mkdir(parents=True)
            (before / stage.AGP_PATH).write_bytes(_SOURCE)
            label = {'security.selinux': b'u:object_r:system_file:s0'.hex()}

            def entry(payload):
                return (stat.S_IFREG | 0o644, 0, 0, sha256(payload).hexdigest(), label, 0)

            old = {stage.AGP_PATH: entry(_SOURCE), 'other': entry(b'old')}
            new = {**old, stage.AGP_PATH: entry(_EXPECTED)}
            with patch.multiple(stage, AGP_SHA256=sha256(_SOURCE).hexdigest(),
                                AGP_PATCHED_SHA256=sha256(_EXPECTED).hexdigest()):
                with patch('verify_dsu_r18.inventory', side_effect=[old, new]), \
                        patch('verify_dsu_r18.compare_structure', return_value=[]):
                    report = verify_paths('system', before, after, 'r37')
                self.assertEqual(report['modified_paths'], [stage.AGP_PATH])
                for candidate in (old, {**new, 'other': entry(b'new')}):
                    with self.subTest(candidate=candidate), \
                            patch('verify_dsu_r18.inventory', side_effect=[old, candidate]), \
                            patch('verify_dsu_r18.compare_structure', return_value=[]):
                        with self.assertRaisesRegex(ValueError, 'Unexpected system changes'):
                            verify_paths('system', before, after, 'r37')

    def test_packager_requires_r36_system_pin_and_keeps_other_partitions(self):
        with TemporaryDirectory() as directory:
            work = Path(directory)
            (work / 'r37').mkdir()
            report_path = work / 'r37/system-verification.json'
            baseline = {'bytes': 4096, 'sha256': 'a' * 64}
            images = {name: work / 'r36' / f'{name}.img' for name in IMAGES}
            pins = {f'{name}_a': baseline.copy() for name in IMAGES}
            report = {'release': 'r37', 'modified_paths': [stage.AGP_PATH], 'added_paths': [],
                      'payload_sha256': {stage.AGP_PATH: stage.AGP_PATCHED_SHA256},
                      'baseline': baseline, 'bytes': 4096, 'sha256': 'b' * 64}
            report_path.write_text(json.dumps(report))
            with patch('prepare_dsu_r18.WORK', work), patch('build_dsu.r37_baseline',
                    side_effect=lambda: (images.copy(), pins.copy(), 'r36.zip')):
                resulting_images, resulting_pins, name = r37_inputs()
                self.assertTrue(name.endswith('-r37-agp-smooth-switch.zip'))
                self.assertEqual(resulting_images['system'], work / 'r37/system.img')
                self.assertEqual(resulting_pins['system_a'], report)
                for partition in IMAGES.keys() - {'system'}:
                    self.assertEqual(resulting_images[partition], images[partition])
                    self.assertEqual(resulting_pins[f'{partition}_a'], pins[f'{partition}_a'])
                report['baseline'] = {**baseline, 'sha256': 'c' * 64}
                report_path.write_text(json.dumps(report))
                with self.assertRaisesRegex(ValueError, 'r37 system image did not pass readback'):
                    r37_inputs()


if __name__ == '__main__':
    unittest.main()
