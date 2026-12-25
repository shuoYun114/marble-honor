"""Exercise the r25 panel limit against the pinned r18 AGP XML."""

from hashlib import sha256
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from prepare_dsu_r18 import AGP_PATH
import stage_r25_panel_limit as stage


class PanelLimitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = stage.AGP_SOURCE.read_bytes()

    def test_changes_only_the_seven_target_lines(self):
        self.assertEqual(stage.AGP_PATH, AGP_PATH)
        self.assertEqual(sha256(self.source).hexdigest(),
                         '54d4aea00477bfa5b42b0e1d068ace78afb2a4a9d3ae3fb9f50ef3422e56eb6c')
        # One-based line numbers in the pinned r18 file.
        expected = self.source.splitlines(keepends=True)
        expected[22 - 1] = expected[22 - 1].replace(b'144', b'120')
        expected[29 - 1] = expected[29 - 1].replace(b'185', b'120')
        expected[30 - 1] = expected[30 - 1].replace(b'185', b'120')
        expected[786 - 1] = b''
        expected[787 - 1] = expected[787 - 1].replace(b'"1"', b'"0"')
        expected[788 - 1] = b''
        expected[797 - 1] = expected[797 - 1].replace(b'value="1"', b'value="0"')
        self.assertEqual(stage.patch_panel_limit(self.source), b''.join(expected))

    def test_panel_policies_and_setting_ids(self):
        candidate = stage.patch_panel_limit(self.source)
        dynamic_path = 'Params[@name="dynamic_fps_config"]'
        before = ET.fromstring(self.source).find(dynamic_path)
        after = ET.fromstring(candidate).find(dynamic_path)
        policy_path = 'Param[@name="custom_ploy"]/Ploy'
        before_policies = before.findall(policy_path)
        after_policies = after.findall(policy_path)
        self.assertEqual(len(before_policies), len(after_policies))
        limits = {'5': ('120', '120'), '44': ('60', '120'), '45': ('120', '120')}
        for old, new in zip(before_policies, after_policies):
            policy_id = old.get('name')
            with self.subTest(policy_id=policy_id):
                attributes = old.attrib.copy()
                if policy_id in limits:
                    attributes['min'], attributes['max'] = limits[policy_id]
                self.assertEqual(new.attrib, attributes)
                self.assertLessEqual(int(new.get('max')), 120)

        settings_path = 'Param[@name="setting_config"]'
        settings = after.find(settings_path)
        self.assertEqual(ET.tostring(settings), ET.tostring(before.find(settings_path)))
        self.assertEqual([(node.get('id'), node.get('value')) for node in settings],
                         [('0', '2'), ('1', '4'), ('2', '4'), ('3', '3'), ('100', '45')])

        custom_path = 'Param[@name="support_high_refresh_rate_custom"]'
        custom = after.find(custom_path)
        self.assertEqual([(node.get('freq'), node.get('code'))
                          for node in custom.findall('refresh_rate_app_code')],
                         [('60', '2'), ('90', '3'), ('120', '4')])
        extreme = custom.find('extreme_high_mode')
        self.assertEqual(extreme.get('value'), '0')
        self.assertEqual(extreme.findall('supported_refresh_rate'), [])
        self.assertEqual([node.attrib for node in extreme.findall('supported_pkg')],
                         [node.attrib for node in before.findall(
                             f'{custom_path}/extreme_high_mode/supported_pkg')])
        self.assertEqual(after.find('Param[@name="support_notify_tp_to_144hz"]').get('value'), '0')
        fake_path = './/Param[@name="game_fake_smemc_fps_map"]'
        self.assertEqual(ET.tostring(ET.fromstring(candidate).find(fake_path)),
                         ET.tostring(ET.fromstring(self.source).find(fake_path)))

    def test_rejects_unpinned_input(self):
        for content in (self.source + b'\n', stage.patch_panel_limit(self.source)):
            with self.subTest(digest=sha256(content).hexdigest()):
                with self.assertRaisesRegex(ValueError, 'r18 .* SHA-256 .* does not match'):
                    stage.patch_panel_limit(content)

    def test_requires_parseable_xml_and_unique_target_lines(self):
        row = b'        <refresh_rate_app_code freq = "185" code = "45"/>\n'
        for content, error in (
            (self.source.replace(b'</Config>', b''), 'Malformed AGP XML'),
            (self.source.replace(row, b''), 'exactly one AGP line'),
            (self.source.replace(row, row + row), 'exactly one AGP line'),
        ):
            with self.subTest(error=error):
                # Repin the test inputs to exercise validation after the hash check.
                with patch.object(stage, 'AGP_SHA256', sha256(content).hexdigest()):
                    with self.assertRaisesRegex(ValueError, error):
                        stage.patch_panel_limit(content)


if __name__ == '__main__':
    unittest.main()
