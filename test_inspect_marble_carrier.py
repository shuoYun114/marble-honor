import unittest
from unittest.mock import patch

import inspect_marble_carrier as carrier


def mapping(*rules):
    rows = ''.join('<dict>' + ''.join(f'<string key="{k}">{v}</string>' for k, v in rule.items())
                   + '</dict>' for rule in rules)
    return f'<config><dict><array key="carrier">{rows}</array></dict></config>'.encode()


RULE = dict(mcc_mnc='00101', operator_key='00101F01', rule_id='0x41',
            match_file='0x6f38', match_path='0x3F007F20')


class MappingTests(unittest.TestCase):
    def test_r50_preinstalled(self):
        self.assertEqual(carrier.inspect(carrier.IMAGE), {
            'sha256': '7eddbd04b581dbed6af1ecf4e8264d9034237d62ea243bf2e4da2dc1fc0f8d38',
            'rules': 2267, 'networks': 1735, 'domestic_networks': 21, 'domestic_defaults': 21,
            'domestic_special_rules': 0, 'special_rules': 4, 'special_groups': 2, 'path_conflicts': 0})

    def test_same_file_multiple_paths(self):
        report = carrier.summarize(mapping(RULE, RULE, dict(RULE, match_path='0x3F007F43',
                                                           operator_key='00101F02', rule_id='65')))
        self.assertEqual(report['path_conflicts'], 1)
        self.assertEqual(report['special_groups'], 1)
        self.assertNotIn('00101F02', str(report))

    def test_exact_match_and_leading_zero(self):
        other = dict(RULE, match_path='0x3f007f20')
        self.assertEqual(carrier.summarize(mapping(RULE, other))['path_conflicts'], 1)
        report = carrier.summarize(mapping(RULE, RULE, dict(other, mcc_mnc='000101'),
                                           dict(other, match_file='0x6F38')))
        self.assertEqual(report['networks'], 2)
        self.assertEqual(report['special_groups'], 3)
        self.assertEqual(report['path_conflicts'], 0)

    def test_malformed_rules(self):
        for key, value in [('match_path', ''), ('match_file', '0x123'), ('rule_id', '0xZ'),
                           ('mcc_mnc', '0010'), ('operator_key', '')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                carrier.summarize(mapping(RULE, RULE | {key: value}))
        for xml in [mapping(), mapping(RULE).replace(b'key="match_file"', b'key="match_path"'),
                    mapping(RULE).replace(b'<dict><string', b'<dict><null/><string')]:
            with self.assertRaises(ValueError):
                carrier.summarize(xml)

    def test_ambiguous_source(self):
        for names in [[], ['other/simInfo_mapping.xml'], [carrier.MAPPING, 'dup/simInfo_mapping.xml']]:
            with patch.object(carrier, 'inventory', return_value=names), self.assertRaises(ValueError):
                carrier.inspect(carrier.IMAGE)
