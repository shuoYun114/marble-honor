"""Regression checks for the offline r18 AGP XML patch."""

from hashlib import sha256
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import stage_r18_agp as stage


FIXED_90 = b'<Ploy  name ="3" isDynamic="0" lightLimit="0" min="90" max="90"/>'
SETTING_100 = b'    <setting id="100" value="45">\n'
BASE = b'''<?xml version="1.0" encoding="utf-8"?>
<Config>
<!-- retain comment, whitespace, and UTF-8: \xe5\x88\xb7\xe6\x96\xb0 -->\x20\x20
<Params name="dynamic_fps_config" value="1">
<Param name="custom_ploy">
''' + FIXED_90 + b'''
</Param>
<Param name="setting_config" >
    <setting id="0" value="2"/>
    <setting id="1" value="4"/>
        <setting id="2" value="4"/>
    <setting id="100" value="45">
        <switch name="app_default" value="45" />
        <switch name="game_default" value="45" />
    </setting>
</Param>
</Params>
</Config>'''


class AgpPatchTest(unittest.TestCase):
    def patch_fixture(self, content):
        # Repin the fixture so malformed inputs reach XML and layout checks.
        with patch.object(stage, 'AGP_SHA256', sha256(content).hexdigest()):
            return stage.patch_agp_config(content)

    def test_inserts_only_fixed_90_setting_before_100(self):
        candidate = self.patch_fixture(BASE)
        offset = BASE.index(SETTING_100)
        added_size = len(candidate) - len(BASE)
        self.assertEqual(candidate[:offset] + candidate[offset + added_size:], BASE)
        settings = ET.fromstring(candidate).findall('.//Param[@name="setting_config"]/setting')
        self.assertEqual([node.get('id') for node in settings], ['0', '1', '2', '3', '100'])
        self.assertEqual(settings[3].attrib, {'id': '3', 'value': '3'})
        self.assertEqual([(node.tag, node.attrib) for node in settings[3]], [
            ('switch', {'name': 'app_default', 'value': '3'}),
            ('switch', {'name': 'game_default', 'value': '3'}),
        ])

    def test_rejects_unpinned_input(self):
        with self.assertRaisesRegex(ValueError, 'reference SHA-256'):
            stage.patch_agp_config(BASE)

    def test_rejects_malformed_xml_and_wrong_policy(self):
        for content, error in (
            (BASE.replace(b'</Config>', b''), 'Malformed AGP XML'),
            (BASE.replace(b'max="90"', b'max="120"'), 'fixed 90 Hz policy 3'),
            (BASE.replace(b'isDynamic="0"', b'isDynamic="1"'), 'fixed 90 Hz policy 3'),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                self.patch_fixture(content)

    def test_rejects_duplicates_and_existing_setting_3(self):
        for content, error in (
            (BASE.replace(b'</Params>', b'<Param name="setting_config"/></Params>'), 'one setting_config'),
            (BASE.replace(FIXED_90, FIXED_90 + FIXED_90), 'fixed 90 Hz policy 3'),
            (BASE.replace(SETTING_100, b'<setting id="2" value="4"/>\n' + SETTING_100), 'baseline setting IDs'),
            (BASE.replace(SETTING_100, b'<setting id="3" value="3"/>\n' + SETTING_100), 'baseline setting IDs'),
            (BASE.replace(SETTING_100, b'<!--\n' + SETTING_100 + b'-->\n' + SETTING_100), 'byte insertion point'),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                self.patch_fixture(content)


if __name__ == '__main__':
    unittest.main()
