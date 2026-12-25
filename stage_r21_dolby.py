#!/usr/bin/env python3
"""Stage the offline r21 Dolby music candidate from the pinned r16 SKU XML."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

WORK = Path(__file__).resolve().parent / 'work/dsu'
DOLBY_SOURCE = WORK / 'dolby-reference/audio_effects.xml'
DOLBY_SHA256 = '5cb3b5f5e63a154b336f948c064141a503514b678d83e962bcbaf6e937932224'
OUTPUT = WORK / 'r21/audio_effects.xml'

NS = '{http://schemas.android.com/audio/audio_effects_conf/v2_0}'
DAP_UUID = '9d4921da-8225-4f29-aefa-39537a04bcaa'
HARDWARE_LINE = f'\n        <effect name="dap" library="dap" uuid="{DAP_UUID}"/>\n'.encode()
MUSIC_EMPTY = b'\n        <stream type="music">\n            \n        </stream>\n'
MUSIC_APPLY = MUSIC_EMPTY.replace(b'            \n', b'            <apply effect="dap_mod"/>\n')


def parse_xml(content: bytes) -> ET.Element:
    try:
        return ET.fromstring(content, parser=ET.XMLParser(
            target=ET.TreeBuilder(insert_comments=True, insert_pis=True)))
    except ET.ParseError as error:
        raise ValueError(f'Malformed Dolby XML: {error}') from error


def section(root: ET.Element, name: str) -> ET.Element:
    matches = root.findall(NS + name)
    if len(matches) != 1:
        raise ValueError(f'Expected one {name} section')
    return matches[0]


def structure(node: ET.Element) -> tuple:
    # Byte auditing handles indentation and all content outside the XML root.
    return (node.tag, node.attrib, (node.text or '').strip(), (node.tail or '').strip(),
            tuple(structure(child) for child in node))


def patch_audio_effects(content: bytes) -> bytes:
    """Remove the duplicate hardware effect and apply the software effect to music."""
    digest = sha256(content).hexdigest()
    if digest != DOLBY_SHA256:
        raise ValueError(f'Dolby reference SHA-256 {digest} does not match {DOLBY_SHA256}')
    root = parse_xml(content)
    if root.tag != NS + 'audio_effects_conf' or root.attrib != {'version': '2.0'}:
        raise ValueError('Expected the v2 audio effects config')

    libraries = section(root, 'libraries')
    effects = section(root, 'effects')
    postprocess = section(root, 'postprocess')
    names = ('dap_mod', 'dap')
    paths = ('libswdap.so', 'libhwdap.so')
    dap_libraries = [node for node in libraries.iter()
                     if node.get('name') in names or node.get('path') in paths]
    if (len(dap_libraries) != 2 or any(
            node not in libraries or node.tag != NS + 'library' or len(node)
            or node.attrib != {'name': name, 'path': path}
            for node, name, path in zip(dap_libraries, names, paths))):
        raise ValueError('Expected exactly the software and hardware Dolby library declarations')

    registrations = [node for node in effects.iter()
                     if node.get('name') in names or (node.get('uuid') or '').lower() == DAP_UUID]
    if (len(registrations) != 2 or any(
            node not in effects or node.tag != NS + 'effect' or len(node)
            or node.attrib != {'name': name, 'library': name, 'uuid': DAP_UUID}
            for node, name in zip(registrations, names))):
        raise ValueError('Expected the software Dolby registration before exactly one hardware duplicate')

    streams = [node for node in postprocess.iter() if node.get('type') == 'music']
    if len(streams) != 1:
        raise ValueError('Expected one music stream in postprocess')
    music = streams[0]
    if (music not in postprocess or music.tag != NS + 'stream' or music.attrib != {'type': 'music'}
            or len(music) or (music.text or '').strip()):
        raise ValueError('Expected the music postprocess stream to be empty')

    if content.count(HARDWARE_LINE) != 1 or content.count(MUSIC_EMPTY) != 1:
        raise ValueError('Expected unique byte anchors for the hardware registration and music stream')
    offset = content.index(HARDWARE_LINE)
    candidate = content.replace(HARDWARE_LINE, b'\n', 1).replace(MUSIC_EMPTY, MUSIC_APPLY, 1)

    # Audit both the XML tree and the exact bytes before publishing the candidate.
    effects.remove(registrations[1])
    ET.SubElement(music, NS + 'apply', {'effect': 'dap_mod'})
    if structure(parse_xml(candidate)) != structure(root):
        raise ValueError('Candidate has unexpected XML changes')
    restored = candidate.replace(MUSIC_APPLY, MUSIC_EMPTY, 1)
    if restored[:offset] + HARDWARE_LINE + restored[offset + 1:] != content:
        raise ValueError('Candidate failed byte preservation audit')
    return candidate


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=DOLBY_SOURCE, help='pinned Dolby reference XML')
    parser.add_argument('--output', type=Path, default=OUTPUT, help='r21 candidate XML path')
    args = parser.parse_args(argv)

    try:
        if args.output.resolve() in (args.input.resolve(), DOLBY_SOURCE.resolve()):
            raise ValueError('Candidate path must differ from the reference XML path')
        candidate = patch_audio_effects(args.input.read_bytes())
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=args.output.parent) as staging:
            pending = Path(staging) / args.output.name
            pending.write_bytes(candidate)
            pending.replace(args.output)
    except (OSError, ValueError) as error:
        parser.error(str(error))

    print(json.dumps({'output': str(args.output), 'input_sha256': DOLBY_SHA256,
                      'sha256': sha256(candidate).hexdigest()}, indent=2))


if __name__ == '__main__':
    main()
