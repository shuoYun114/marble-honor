"""Set the r37 product default and both marble panel mappings to 380 DPI."""

from functools import partial
from hashlib import sha256
from xml.etree import ElementTree as ET
from xml.parsers import expat

from prepare_dsu_r7_product import PANEL_PATHS
from stage_r33_agp_default import PROP_PATH, PROP_PATCHED_SHA256 as PROP_SHA256

_PROP_KEY = b'ro.sf.lcd_density'
_PROP_BEFORE = _PROP_KEY + b'=392'
_PROP_AFTER = _PROP_KEY + b'=380'
_PANEL_BEFORE = b'<density>392</density>'
_PANEL_AFTER = b'<density>380</density>'


def patch_prop(content: bytes) -> bytes:
    """Edit the density in r37's inherited r33 build.prop."""
    digest = sha256(content).hexdigest()
    if digest != PROP_SHA256:
        raise ValueError(f'r37 product {PROP_PATH} SHA-256 {digest} does not match {PROP_SHA256}')

    lines = content.splitlines(keepends=True)
    matches = [index for index, line in enumerate(lines) if line.partition(b'=')[0].strip() == _PROP_KEY]
    if len(matches) != 1 or lines[matches[0]].rstrip(b'\r\n') != _PROP_BEFORE:
        raise ValueError(f'Expected exactly one {_PROP_BEFORE.decode()} assignment in {PROP_PATH}')
    index = matches[0]
    lines[index] = _PROP_AFTER + lines[index][len(_PROP_BEFORE):]
    return b''.join(lines)


def patch_panel(path: str, content: bytes) -> bytes:
    """Edit the inherited r29 panel XML at the 1080x2400 density value."""
    # Record the original XML offsets so comments and other density rows can
    # contain the same bytes without being edited.
    tree = ET.TreeBuilder()
    parser = expat.ParserCreate(namespace_separator='}')
    offsets = {}

    def start(tag, attrs):
        element = tree.start(tag, attrs)
        if tag == 'density':
            offsets[element] = parser.CurrentByteIndex

    parser.StartElementHandler = start
    parser.EndElementHandler = tree.end
    parser.CharacterDataHandler = tree.data
    try:
        parser.Parse(content, True)
    except expat.ExpatError as error:
        raise ValueError(f'Malformed panel XML in {path}: {error}') from error
    root = tree.close()

    mappings = root.findall('densityMapping')
    if root.tag != 'displayConfiguration' or len(mappings) != 1:
        raise ValueError(f'Expected one displayConfiguration/densityMapping in {path}')
    rows = mappings[0].findall('density[width="1080"][height="2400"]')
    if len(rows) != 1:
        raise ValueError(f'Expected exactly one 1080x2400 density row in {path}')
    row = rows[0]
    densities = row.findall('density')
    if len(row.findall('width')) != 1 or len(row.findall('height')) != 1 or len(densities) != 1:
        raise ValueError(f'Unexpected 1080x2400 density row in {path}')
    offset = offsets[densities[0]]
    if not content.startswith(_PANEL_BEFORE, offset):
        raise ValueError(f'Expected {_PANEL_BEFORE.decode()} for 1080x2400 in {path}')
    return content[:offset] + _PANEL_AFTER + content[offset + len(_PANEL_BEFORE):]


TRANSFORMS = {PROP_PATH: patch_prop, **{path: partial(patch_panel, path) for path in PANEL_PATHS}}
