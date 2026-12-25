"""r41 product 分区修复：将全系统 DPI 调整为 375 并合入高优先级关于本机 r41 静态覆盖包。"""

from functools import partial
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from xml.parsers import expat

from prepare_dsu_r7_product import PANEL_PATHS, add
from prepare_dsu_r18 import WORK, replace_tar_entries
from stage_r33_agp_default import PROP_PATH, patch_prop as patch_r33_prop
from stage_r38_density import TRANSFORMS as R38_TRANSFORMS
from stage_r38_display_product import (
    ICON_PATH,
    ICON_SHA256,
    PAYLOAD_SHA256 as R38_PAYLOAD_SHA256,
)

ABOUT_R41_PATH = 'overlay/MarblePortAboutR41.apk'
ABOUT_R41_SHA256 = 'e8f5427adaec6264cd519b46d9afac836c76c6b998740daa0a10e39ae90c1e71'

_PROP_KEY = b'ro.sf.lcd_density'
_PROP_BEFORE = _PROP_KEY + b'=380'
_PROP_AFTER = _PROP_KEY + b'=375'
_PANEL_BEFORE = b'<density>380</density>'
_PANEL_AFTER = b'<density>375</density>'


def patch_prop_375(content: bytes) -> bytes:
    """将 r38 product etc/build.prop 中的 ro.sf.lcd_density 从 380 调整为 375。"""
    expected = R38_PAYLOAD_SHA256[PROP_PATH]
    digest = sha256(content).hexdigest()
    if digest != expected:
        raise ValueError(f'r38 product {PROP_PATH} SHA-256 {digest} does not match {expected}')

    lines = content.splitlines(keepends=True)
    matches = [index for index, line in enumerate(lines) if line.partition(b'=')[0].strip() == _PROP_KEY]
    if len(matches) != 1 or lines[matches[0]].rstrip(b'\r\n') != _PROP_BEFORE:
        raise ValueError(f'Expected exactly one {_PROP_BEFORE.decode()} assignment in {PROP_PATH}')
    index = matches[0]
    lines[index] = _PROP_AFTER + lines[index][len(_PROP_BEFORE):]
    return b''.join(lines)


def patch_panel_375(path: str, content: bytes) -> bytes:
    """将 r38 面板配置 XML 中 1080x2400 条目的 density 从 380 调整为 375。"""
    expected = R38_PAYLOAD_SHA256[path]
    digest = sha256(content).hexdigest()
    if digest != expected:
        raise ValueError(f'r38 product {path} SHA-256 {digest} does not match {expected}')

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


TRANSFORMS = {
    PROP_PATH: patch_prop_375,
    **{path: partial(patch_panel_375, path) for path in PANEL_PATHS},
}

EXPECTED_MODIFIED_SHA256 = {
    PROP_PATH: '0ed0a83833cd351e9ecb1ee53365c44530587292f3a5f7ae202fe7c391e9e9f3',
    'etc/displayconfig/display_id_4630946370515662721.xml': 'd046f907d423408939877d7e7a7c7a95b54500838411c184d055585c3fb3627c',
    'etc/displayconfig/display_id_4630946480857061761.xml': 'de3ab8ae5f2ef3d34434926019c2553435403e5e225ad18873fad6633a096685',
}

EXPECTED_ADDED_SHA256 = {
    ABOUT_R41_PATH: ABOUT_R41_SHA256,
}


def stage_product(destination: Path) -> None:
    """基于 r29 product.tar 依次重放 r33+r38 并叠加 r41（375 DPI + About R41 静态 RRO）。"""
    icon = (WORK / 'r38/icon-mask/MarblePortIconMask.apk').read_bytes()
    if sha256(icon).hexdigest() != ICON_SHA256:
        raise ValueError('r38 icon mask APK does not match the signed release pin')
    about_r41 = (WORK / 'r41/about/MarblePortAboutR41.apk').read_bytes()
    if sha256(about_r41).hexdigest() != ABOUT_R41_SHA256:
        raise ValueError('r41 about overlay APK does not match the signed release pin')

    # 从 r29 product.tar 完整重放到 r41，避免中间重复解包镜像
    full_transforms = {
        PROP_PATH: lambda value: patch_prop_375(R38_TRANSFORMS[PROP_PATH](patch_r33_prop(value))),
        **{
            path: (lambda value, p=path: patch_panel_375(p, R38_TRANSFORMS[p](value)))
            for path in PANEL_PATHS
        },
    }
    with TemporaryDirectory(dir=destination.parent) as tmp:
        scratch = Path(tmp) / 'product.tar'
        replace_tar_entries(WORK / 'r29/product.tar', scratch, full_transforms)
        with tarfile.open(scratch, 'r') as check_arc:
            existing = {item.name.removeprefix('./') for item in check_arc}
            overlap = {ICON_PATH, ABOUT_R41_PATH} & existing
            if overlap:
                raise ValueError(f'TAR already contains overlay additions: {sorted(overlap)}')
        with tarfile.open(scratch, 'a', format=tarfile.PAX_FORMAT) as archive:
            add(archive, ICON_PATH, BytesIO(icon), len(icon))
            add(archive, ABOUT_R41_PATH, BytesIO(about_r41), len(about_r41))
        scratch.replace(destination)
