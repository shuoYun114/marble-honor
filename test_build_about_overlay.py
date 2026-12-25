"""Check the About Phone additions and Settings resource map."""
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from build_about_overlay import (
    ANDROID, DEVICE_INFO_PATH, PORT_INFO_PATH, PORT_MAP_PATH, SETTINGS_TAR_PATH,
    device_info, extract_settings_apk, verify_layout, verify_resource_map,
)


MAP_ID = '@0x80010001'
LAYOUT_ID = '@0x80010000'
MANIFEST = [
    'E: manifest',
    '  E: overlay',
    '    A: android:targetPackage(0x01010021)="com.android.settings" (Raw: "com.android.settings")',
    f'    A: resourcesMap(0x01010600)={MAP_ID}',
    '  E: application',
]
RESOURCE_MAP = [
    'E: overlay',
    '  E: item',
    '    A: target="xml/device_info_settings" (Raw: "xml/device_info_settings")',
    f'    A: value={LAYOUT_ID}',
]


STATUS_PREFERENCE = 'com.hihonor.settingslib.preference.StatusPreference'
ORIGINAL_PREFIX = f'''N: android={ANDROID} (line=16)
  E: PreferenceScreen (line=16)
    E: com.hihonor.settingslib.preference.HwPreferenceCategory (line=76)
      E: {STATUS_PREFERENCE} (line=116)
        A: {ANDROID}:key(0x010101e8)="magic_version" (Raw: "magic_version")
        A: {ANDROID}:summary(0x010101e9)=@0x7f130902
'''
ORIGINAL_SUFFIX = f'''      E: com.android.settings.FirmwareVersionPreference (line=122)
        A: {ANDROID}:key(0x010101e8)="firmware_version" (Raw: "firmware_version")
'''


def compiled_row(key, title, summary, *, raw_summary=None):
    return f'''      E: {STATUS_PREFERENCE} (line=27)
        A: {ANDROID}:persistent(0x0101000d)=false
        A: {ANDROID}:title(0x010101e1)="{title}" (Raw: "{title}")
        A: {ANDROID}:selectable(0x010101e6)=false
        A: {ANDROID}:key(0x010101e8)="{key}" (Raw: "{key}")
        A: {ANDROID}:summary(0x010101e9)="{summary}" (Raw: "{raw_summary or summary}")
'''


class AboutLayoutTest(unittest.TestCase):
    def test_generated_row_position_attributes_and_release_gate(self):
        names = {'0x7f130902': 'string/device_info_default'}
        android = f'{{{ANDROID}}}'
        for version in ('r12', 'r13', 'r14', 'r15', 'r16', 'r17', 'r18', 'r100'):
            with self.subTest(version=version):
                rows = list(device_info(ORIGINAL_PREFIX + ORIGINAL_SUFFIX, names, version)[0])
                expected = [('marble_port_version', '移植版本', version)]
                if version in ('r17', 'r18', 'r100'):
                    expected.append(('marble_port_author', '作者', '酷安@烁云辉霞'))
                self.assertEqual([row.get(android + 'key') for row in rows],
                                 ['magic_version', *(key for key, _, _ in expected), 'firmware_version'])
                for row, (key, title, summary) in zip(rows[1:-1], expected):
                    self.assertEqual(row.tag, STATUS_PREFERENCE)
                    self.assertEqual(list(row.attrib.items()), [
                        (android + 'key', key), (android + 'title', title),
                        (android + 'summary', summary), (android + 'selectable', 'false'),
                        (android + 'persistent', 'false'),
                    ])

    def verify_compiled(self, layout, version):
        settings, overlay = 'Settings.apk', 'unsigned.apk'
        dumps = {
            ('dump', 'xmltree', settings, '--file', DEVICE_INFO_PATH): ORIGINAL_PREFIX + ORIGINAL_SUFFIX,
            ('dump', 'xmltree', overlay, '--file', PORT_INFO_PATH): layout,
            ('dump', 'xmltree', overlay, '--file', 'AndroidManifest.xml'): '\n'.join([
                *MANIFEST, '    A: hasCode(0x0101000c)=false',
            ]),
            ('dump', 'xmltree', overlay, '--file', PORT_MAP_PATH): '\n'.join(RESOURCE_MAP),
            ('dump', 'resources', '--no-values', overlay): '\n'.join([
                f'  resource {MAP_ID[1:]} xml/port_resources_map',
                f'  resource {LAYOUT_ID[1:]} xml/port_device_info_settings',
            ]),
        }
        with patch('build_about_overlay.tool', side_effect=lambda aapt2, *args: dumps[args]):
            verify_layout('aapt2', settings, overlay, version)

    def test_verifies_compiled_rows_and_rejects_stale_or_changed_layouts(self):
        legacy = compiled_row('marble_port_version', '移植版本', 'r16')
        version = compiled_row('marble_port_version', '移植版本', 'r17')
        author = compiled_row('marble_port_author', '作者', '酷安@烁云辉霞')
        wrong_summary = compiled_row('marble_port_author', '作者', r'酷安\@烁云辉霞',
                                     raw_summary='酷安@烁云辉霞')
        self.verify_compiled(ORIGINAL_PREFIX + legacy + ORIGINAL_SUFFIX, 'r16')
        self.verify_compiled(ORIGINAL_PREFIX + version + author + ORIGINAL_SUFFIX, 'r17')
        for release, rows, error in (
            ('r16', legacy + author, 'Other About Phone resources changed'),
            ('r17', version, 'marble_port_author'),
            ('r17', author + version, 'marble_port_version'),
            ('r17', version + author.replace('作者', '开发者'), 'marble_port_author'),
            ('r17', version + author.replace('酷安@烁云辉霞', '酷安'), 'marble_port_author'),
            ('r17', version + wrong_summary, 'marble_port_author'),
            ('r17', version + author.replace(STATUS_PREFERENCE, 'Preference'), 'marble_port_author'),
            ('r17', version + author.replace('selectable(0x010101e6)=false',
                                              'selectable(0x010101e6)=true'), 'marble_port_author'),
            ('r17', version + author + author, 'Other About Phone resources changed'),
        ):
            with self.subTest(release=release, rows=rows):
                with self.assertRaisesRegex(ValueError, error):
                    self.verify_compiled(ORIGINAL_PREFIX + rows + ORIGINAL_SUFFIX, release)
        with self.assertRaisesRegex(ValueError, 'Other About Phone resources changed'):
            self.verify_compiled(ORIGINAL_PREFIX + version + author +
                                 ORIGINAL_SUFFIX.replace('firmware_version', 'other_version'), 'r17')


class SettingsExtractionTest(unittest.TestCase):
    def test_reads_single_settings_apk_and_refuses_ambiguous_or_link_entries(self):
        payload = b'original Settings fixture'
        with TemporaryDirectory() as directory:
            root = Path(directory)
            system_tar = root / 'system.tar'
            destination = root / 'Settings.apk'
            with tarfile.open(system_tar, 'w:') as archive:
                member = tarfile.TarInfo('./' + SETTINGS_TAR_PATH)
                member.size = len(payload)
                archive.addfile(member, BytesIO(payload))
            self.assertEqual(extract_settings_apk(system_tar, destination), destination)
            self.assertEqual(destination.read_bytes(), payload)
            with self.assertRaises(FileExistsError):
                extract_settings_apk(system_tar, destination)

            for kind in ('duplicate', 'symlink', 'missing'):
                with self.subTest(kind=kind):
                    with tarfile.open(system_tar, 'w:') as archive:
                        if kind == 'duplicate':
                            archive.addfile(member, BytesIO(payload))
                            archive.addfile(member, BytesIO(payload))
                        elif kind == 'symlink':
                            link = tarfile.TarInfo(SETTINGS_TAR_PATH)
                            link.type = tarfile.SYMTYPE
                            link.linkname = 'elsewhere.apk'
                            archive.addfile(link)
                    untouched = root / 'untouched.apk'
                    with self.assertRaisesRegex(ValueError, 'exactly one regular'):
                        extract_settings_apk(system_tar, untouched)
                    self.assertFalse(untouched.exists())


class AboutResourceMapTest(unittest.TestCase):
    def test_accepts_the_settings_about_layout_mapping(self):
        verify_resource_map(MANIFEST, RESOURCE_MAP, MAP_ID, LAYOUT_ID)

    def test_rejects_mismatched_overlay_target_or_reference(self):
        for original, replacement in (
            ('com.android.settings', 'com.android.systemui'),
            (MAP_ID, '@0x80010002'),
        ):
            with self.subTest(original=original):
                manifest = [line.replace(original, replacement) for line in MANIFEST]
                with self.assertRaisesRegex(ValueError, 'expected Settings resource map'):
                    verify_resource_map(manifest, RESOURCE_MAP, MAP_ID, LAYOUT_ID)

    def test_rejects_incorrect_or_additional_resource_replacements(self):
        for mapping in (
            [line.replace('xml/device_info_settings', 'xml/wifi') for line in RESOURCE_MAP],
            [line.replace(LAYOUT_ID, '@0x80010002') for line in RESOURCE_MAP],
            RESOURCE_MAP + ['  E: item'],
        ):
            with self.subTest(mapping=mapping):
                with self.assertRaisesRegex(ValueError, 'replace the Settings About Phone layout'):
                    verify_resource_map(MANIFEST, mapping, MAP_ID, LAYOUT_ID)


if __name__ == '__main__':
    unittest.main()
