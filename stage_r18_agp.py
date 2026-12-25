#!/usr/bin/env python3
"""Stage the offline r18 AGP XML candidate from the pinned r17/r16 reference."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

WORK = Path(__file__).resolve().parent / 'work/dsu'
AGP_SOURCE = WORK / 'agp-reference/agp_config.xml'
AGP_SHA256 = '34e3992401ef71ad8a56010ba82f99e1d4e204b1e94ed98f72af83909ce2c043'
OUTPUT = WORK / 'r18/agp_config.xml'

SETTING_100_LINE = b'\n    <setting id="100" value="45">\n'
SETTING_3 = (
    b'    <setting id="3" value="3">\n'
    b'        <switch name="app_default" value="3"/>\n'
    b'        <switch name="game_default" value="3"/>\n'
    b'    </setting>\n'
)


def patch_agp_config(content: bytes) -> bytes:
    """Insert the fixed-90-Hz setting without reserializing the reference XML."""
    digest = sha256(content).hexdigest()
    if digest != AGP_SHA256:
        raise ValueError(f'AGP reference SHA-256 {digest} does not match {AGP_SHA256}')
    try:
        root = ET.fromstring(content)
    except ET.ParseError as error:
        raise ValueError(f'Malformed AGP XML: {error}') from error

    dynamic = root.findall('Params[@name="dynamic_fps_config"]')
    if root.tag != 'Config' or len(dynamic) != 1:
        raise ValueError('Expected one dynamic_fps_config block in Config')
    settings = root.findall('.//Param[@name="setting_config"]')
    if len(settings) != 1 or settings[0] not in dynamic[0]:
        raise ValueError('Expected one setting_config block in dynamic_fps_config')
    entries = [(node.tag, node.get('id'), node.get('value')) for node in settings[0]]
    if entries != [('setting', '0', '2'), ('setting', '1', '4'),
                   ('setting', '2', '4'), ('setting', '100', '45')]:
        raise ValueError('Expected the baseline setting IDs 0, 1, 2, 100 and values 2, 4, 4, 45')

    policy_blocks = dynamic[0].findall('Param[@name="custom_ploy"]')
    policies = dynamic[0].findall('Param[@name="custom_ploy"]/Ploy[@name="3"]')
    fixed_90 = {'name': '3', 'isDynamic': '0', 'lightLimit': '0', 'min': '90', 'max': '90'}
    if (len(policy_blocks) != 1 or len(policies) != 1 or policies[0].attrib != fixed_90
            or len(policies[0]) or (policies[0].text or '').strip()):
        raise ValueError('Expected exactly one fixed 90 Hz policy 3 in custom_ploy')

    # libagp's parser maps setting IDs to values. OnSettingRefreshConfigReceived
    # bounds IDs below 100 by the config count from the map size (HighFreqXmlConfig + 0x160).
    # Add the explicit ID 3 mapping and preserve the existing ID 100 entry.
    if content.count(SETTING_100_LINE) != 1:
        raise ValueError('Expected one byte insertion point before setting ID 100')
    offset = content.index(SETTING_100_LINE) + 1  # Keep the leading newline in place.
    return content[:offset] + SETTING_3 + content[offset:]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=AGP_SOURCE, help='pinned AGP reference XML')
    parser.add_argument('--output', type=Path, default=OUTPUT, help='candidate XML path')
    args = parser.parse_args(argv)

    try:
        if args.input.resolve() == args.output.resolve():
            raise ValueError('Candidate path must differ from the reference XML path')
        candidate = patch_agp_config(args.input.read_bytes())
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=args.output.parent) as staging:
            pending = Path(staging) / args.output.name
            pending.write_bytes(candidate)
            pending.replace(args.output)
    except (OSError, ValueError) as error:
        parser.error(str(error))

    print(json.dumps({'output': str(args.output), 'sha256': sha256(candidate).hexdigest()}, indent=2))


if __name__ == '__main__':
    main()
