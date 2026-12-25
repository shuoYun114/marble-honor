"""Build the About Phone overlay from the pinned Settings resource tree."""
import argparse
from hashlib import file_digest
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import xml.etree.ElementTree as ET

ANDROID = 'http://schemas.android.com/apk/res/android'
PRIVATE_SETTINGS = 'http://schemas.android.com/apk/prv/res/com.android.settings'
SETTINGS_SHA256 = '9541115eb327e2cb514114d06947b9307152d8bad4efb41836ce8a55df4e36b1'
SETTINGS_TAR_PATH = 'system/priv-app/Settings/Settings.apk'
DEVICE_INFO_PATH = 'res/xml/device_info_settings.xml'
PORT_INFO_PATH = 'res/xml/port_device_info_settings.xml'
PORT_MAP_PATH = 'res/xml/port_resources_map.xml'
RESOURCE = re.compile(r'^\s*resource (0x[\da-f]+) ([\w/]+)')
ELEMENT = re.compile(r'^( +)E: ([\w.$-]+) \(line=\d+\)$')
ATTRIBUTE = re.compile(r'^ +A: (.+)\((0x[\da-f]+)\)=(.*)$')
QUOTED = re.compile(r'^"(.*?)"(?: \(Raw: ".*"\))?$')
MANIFEST = '''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="local.marble.port.about">
    <uses-sdk android:minSdkVersion="30" android:targetSdkVersion="36" />
    <overlay android:targetPackage="com.android.settings" android:isStatic="true" android:priority="500"
        android:resourcesMap="@xml/port_resources_map" />
    <application android:hasCode="false" />
</manifest>
'''
MAP = '''<overlay>
    <item target="xml/device_info_settings" value="@xml/port_device_info_settings" />
</overlay>
'''


def tool(aapt, *args):
    return subprocess.run([str(aapt), *map(str, args)], check=True,
                          stdout=subprocess.PIPE, encoding='utf-8').stdout


def _port_rows(version):
    yield 'marble_port_version', '移植版本', version
    if int(version[1:]) >= 17:
        # aapt2 treats a leading @ as a reference. This @ is inside a literal.
        yield 'marble_port_author', '作者', '酷安@烁云辉霞'


def device_info(tree, names, version):
    root = None
    stack = []
    for line in tree.splitlines():
        if node := ELEMENT.fullmatch(line):
            indent, tag = node.groups()
            while stack and stack[-1][0] >= len(indent):
                stack.pop()
            element = ET.Element(tag)
            if stack:
                stack[-1][1].append(element)
            elif root is None:
                root = element
            else:
                raise ValueError('Multiple XML roots')
            stack.append((len(indent), element))
        elif attr := ATTRIBUTE.fullmatch(line):
            name, attr_id, value = attr.groups()
            if attr_id.startswith('0x01'):
                namespace = ANDROID
            elif attr_id.startswith('0x7f'):
                namespace = PRIVATE_SETTINGS
            else:
                raise ValueError(f'Unexpected attribute ID {attr_id}')
            if value.startswith('@0x7f'):
                value = '@*com.android.settings:' + names[value[1:]]
            elif attr_id == '0x7f0403ca' and value == '4':
                value = 'transparent'
            elif quoted := QUOTED.fullmatch(value):
                value = quoted[1]
            elif not (value in ('true', 'false') or value.isdecimal()):
                raise ValueError(f'Unexpected attribute value {value}')
            stack[-1][1].set(f'{{{namespace}}}{name.rsplit(":", 1)[-1]}', value)
        elif line.strip() and not line.lstrip().startswith('N: '):
            raise ValueError(f'Unrecognized XML dump line {line}')
    key = f'{{{ANDROID}}}key'
    anchors = [(parent, index) for parent in root.iter() for index, child in enumerate(parent)
               if child.get(key) == 'magic_version']
    if len(anchors) != 1:
        raise ValueError('The About Phone XML must contain exactly one MagicOS version')
    parent, index = anchors[0]
    if index + 1 == len(parent) or parent[index + 1].get(key) != 'firmware_version':
        raise ValueError('Unexpected position for MagicOS version')
    for offset, (row_key, title, summary) in enumerate(_port_rows(version), start=1):
        item = ET.Element(parent[index].tag, {
            key: row_key, f'{{{ANDROID}}}title': title, f'{{{ANDROID}}}summary': summary,
            f'{{{ANDROID}}}selectable': 'false', f'{{{ANDROID}}}persistent': 'false',
        })
        parent.insert(index + offset, item)
    return root


def verify_resource_map(manifest, mapping, map_id, info_id):
    def attributes(lines):
        values = {}
        for line in lines:
            match = re.fullmatch(r'A: (?:android:)?(\w+)(?:\(0x[\da-f]+\))?=(.+)', line.strip())
            if match:
                key, value = match.groups()
                values[key] = value.split(' (Raw: ', 1)[0].strip('"')
        return values

    overlay_nodes = [index for index, line in enumerate(manifest) if line.strip() == 'E: overlay']
    if len(overlay_nodes) != 1 or not map_id or not info_id:
        raise ValueError('Overlay manifest lacks a unique resource map')
    start = overlay_nodes[0] + 1
    stop = next((index for index in range(start, len(manifest))
                 if manifest[index].lstrip().startswith('E: ')), len(manifest))
    config = attributes(manifest[start:stop])
    if config.get('targetPackage') != 'com.android.settings' or config.get('resourcesMap') != map_id:
        raise ValueError('Overlay manifest does not link the expected Settings resource map')
    tags = [line.strip() for line in mapping if line.lstrip().startswith('E: ')]
    if tags != ['E: overlay', 'E: item'] or attributes(mapping) != {
        'target': 'xml/device_info_settings', 'value': info_id,
    }:
        raise ValueError('Overlay resource map does not replace the Settings About Phone layout')


def verify_layout(aapt2, settings, overlay, version):
    def elements(apk, resource):
        dump = tool(aapt2, 'dump', 'xmltree', apk, '--file', resource)
        normalized = []
        for line in dump.splitlines():
            if not line.lstrip().startswith(('E: ', 'A: ')):
                continue
            line = re.sub(r' \(line=\d+\)$', '', line)
            # aapt2 prints the linked private namespace explicitly. Compare the
            # compiled attribute ID and value while retaining the nesting level.
            line = re.sub(r'(A: )http://schemas.android.com/apk/(?:prv/)?res(?:-auto|/[^:]+):', r'\1', line)
            normalized.append(line)
        root_indent = len(normalized[0]) - len(normalized[0].lstrip())
        return [line[root_indent:] for line in normalized]

    manifest = elements(overlay, 'AndroidManifest.xml')
    if not any(line.strip() == 'E: application' for line in manifest) or not any(
            'hasCode(0x0101000c)=false' in line for line in manifest):
        raise ValueError('Overlay manifest lacks a resource-only application declaration')
    resources = {}
    for line in tool(aapt2, 'dump', 'resources', '--no-values', overlay).splitlines():
        if resource := RESOURCE.match(line):
            resources[resource[2]] = '@' + resource[1]
    map_id = resources.get('xml/port_resources_map')
    info_id = resources.get('xml/port_device_info_settings')
    verify_resource_map(manifest, elements(overlay, PORT_MAP_PATH), map_id, info_id)
    original = elements(settings, DEVICE_INFO_PATH)
    patched = elements(overlay, PORT_INFO_PATH)
    magic_key = re.compile(r' +A: (?:android:)?key\(0x010101e8\)="magic_version"(?: \(Raw: ".*"\))?')
    anchors = [i for i, line in enumerate(original) if magic_key.fullmatch(line)]
    if len(anchors) != 1:
        raise ValueError('The original layout must contain exactly one MagicOS version')
    anchor = anchors[0]
    header = next(line for line in reversed(original[:anchor]) if line.lstrip().startswith('E: '))
    start = next((i for i in range(anchor + 1, len(original))
                  if original[i].lstrip().startswith('E: ')), len(original))
    attr_prefix = header[:header.index('E: ')] + '  A: '
    stop = start
    for key, title, summary in _port_rows(version):
        expected = [
            'persistent(0x0101000d)=false',
            f'title(0x010101e1)="{title}"',
            'selectable(0x010101e6)=false',
            f'key(0x010101e8)="{key}"',
            f'summary(0x010101e9)="{summary}"',
        ]
        end = stop + 1 + len(expected)
        # aapt2 can print a separate source (Raw: ...) string after the linked value.
        actual = [line.removeprefix(attr_prefix).removeprefix('android:').split(' (Raw: ', 1)[0]
                  for line in patched[stop + 1:end]]
        if patched[stop:stop + 1] != [header] or sorted(actual) != sorted(expected):
            raise ValueError(f'Incorrect compiled About Phone row {key} after MagicOS version')
        stop = end
    if patched[:start] + patched[stop:] != original:
        raise ValueError('Other About Phone resources changed during compilation')


def extract_settings_apk(system_tar, destination):
    """Copy only the original Settings APK into the build staging directory."""
    with tarfile.open(system_tar, 'r:') as archive:
        members = [member for member in archive
                   if member.name.removeprefix('./') == SETTINGS_TAR_PATH]
        if len(members) != 1 or not members[0].isreg():
            raise ValueError(f'Expected exactly one regular {SETTINGS_TAR_PATH} in {system_tar}')
        with archive.extractfile(members[0]) as source, destination.open('xb') as target:
            shutil.copyfileobj(source, target, 4 << 20)
    return destination


def build_overlay(aapt2, android_jar, settings, output, version):
    if not re.fullmatch(r'r[1-9]\d*', version):
        raise ValueError('Expected version in rN form')
    with settings.open('rb') as source:
        if file_digest(source, 'sha256').hexdigest() != SETTINGS_SHA256:
            raise ValueError('Settings APK differs from the verified resource base')
    xml_dir = output / 'res/xml'
    xml_dir.mkdir(parents=True, exist_ok=True)
    names = {}
    for line in tool(aapt2, 'dump', 'resources', '--no-values', settings).splitlines():
        if resource := RESOURCE.match(line):
            names[resource[1]] = resource[2]
    tree = tool(aapt2, 'dump', 'xmltree', settings, '--file', DEVICE_INFO_PATH)
    ET.register_namespace('android', ANDROID)
    ET.register_namespace('settings', PRIVATE_SETTINGS)
    result = device_info(tree, names, version)
    ET.indent(result)
    ET.ElementTree(result).write(xml_dir / 'port_device_info_settings.xml', encoding='utf-8', xml_declaration=True)
    (xml_dir / 'port_resources_map.xml').write_text(MAP, encoding='utf-8')
    manifest = output / 'AndroidManifest.xml'
    manifest.write_text(MANIFEST, encoding='utf-8')
    compiled = output / 'compiled.zip'
    unsigned = output / 'unsigned.apk'
    tool(aapt2, 'compile', '--dir', output / 'res', '-o', compiled)
    tool(aapt2, 'link', '-I', android_jar, '-I', settings, '--manifest', manifest,
         '--package-id', '0x80', '--no-resource-deduping', '--no-resource-removal',
         '-o', unsigned, compiled)
    verify_layout(aapt2, settings, unsigned, version)
    if any(key == 'marble_port_author' for key, _, _ in _port_rows(version)):
        print(f'Verified the {version} and 作者 rows and all original About Phone resources')
    else:
        print(f'Verified the {version} row and all original About Phone resources')
    return unsigned


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--aapt2', type=Path, required=True)
    parser.add_argument('--android-jar', type=Path, required=True)
    parser.add_argument('--settings', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--version', required=True)
    args = parser.parse_args()
    build_overlay(args.aapt2, args.android_jar, args.settings, args.output, args.version)


if __name__ == '__main__':
    main()
