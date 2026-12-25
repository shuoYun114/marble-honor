"""Clamp the pinned r18 AGP panel policies to the panel's 120 Hz maximum."""

from hashlib import sha256
from xml.etree import ElementTree as ET

from prepare_dsu_r18 import AGP_PATH, R18

AGP_SOURCE = R18 / 'agp_config.xml'
AGP_SHA256 = '54d4aea00477bfa5b42b0e1d068ace78afb2a4a9d3ae3fb9f50ef3422e56eb6c'

# Keep the policy IDs, including those referenced by setting 100.
LINE_EDITS = {
    b'<Ploy  name ="5" isDynamic="0" lightLimit="0" min="144" max="144"/>\n':
        b'<Ploy  name ="5" isDynamic="0" lightLimit="0" min="120" max="120"/>\n',
    b'<Ploy  name ="44" isDynamic="1" lightLimit="0" min="60" max="185"/>\n':
        b'<Ploy  name ="44" isDynamic="1" lightLimit="0" min="60" max="120"/>\n',
    b'<Ploy  name ="45" isDynamic="0" lightLimit="0" min="185" max="185"/>\n':
        b'<Ploy  name ="45" isDynamic="0" lightLimit="0" min="120" max="120"/>\n',
    b'        <refresh_rate_app_code freq = "185" code = "45"/>\n': b'',
    b'        <extreme_high_mode value = "1">\n': b'        <extreme_high_mode value = "0">\n',
    b'            <supported_refresh_rate value = "185"/>\n': b'',
    b'    <Param name="support_notify_tp_to_144hz" value="1"/>\n':
        b'    <Param name="support_notify_tp_to_144hz" value="0"/>\n',
}


def patch_panel_limit(content: bytes) -> bytes:
    """Edit only the seven pinned AGP lines and validate the XML before returning it."""
    digest = sha256(content).hexdigest()
    if digest != AGP_SHA256:
        raise ValueError(f'r18 {AGP_PATH} SHA-256 {digest} does not match {AGP_SHA256}')

    try:
        if ET.fromstring(content).tag != 'Config':
            raise ValueError('Expected an AGP Config root')

        lines = content.splitlines(keepends=True)
        for before in LINE_EDITS:
            if lines.count(before) != 1:
                raise ValueError(f'Expected exactly one AGP line matching {before.strip()!r}')
        candidate = b''.join(LINE_EDITS.get(line, line) for line in lines)
        ET.fromstring(candidate)
    except ET.ParseError as error:
        raise ValueError(f'Malformed AGP XML: {error}') from error
    return candidate
