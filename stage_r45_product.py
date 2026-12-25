"""r45 产品分区将物理密度校准到 459 DPI，并叠加关于本机 r45 覆盖包。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from prepare_dsu_r7_product import PANEL_PATHS, add
from prepare_dsu_r18 import WORK, replace_tar_entries
from stage_r33_agp_default import PROP_PATH, patch_prop as patch_r33_prop
from stage_r38_density import TRANSFORMS as R38_TRANSFORMS
from stage_r38_display_product import ICON_PATH, ICON_SHA256
from stage_r41_product import (
    ABOUT_R41_PATH,
    ABOUT_R41_SHA256,
    patch_panel_375,
    patch_prop_375,
)
from stage_r42_product import (
    ABOUT_R42_PATH,
    ABOUT_R42_SHA256,
    SYSUI_R42_PATH,
    SYSUI_R42_SHA256,
)
from stage_r43_product import ABOUT_R43_PATH, ABOUT_R43_SHA256
from stage_r44_product import ABOUT_R44_PATH, ABOUT_R44_SHA256

ABOUT_R45_PATH = 'overlay/MarblePortAboutR45.apk'
ABOUT_R45_SHA256 = 'ba79206615ded4afdad220e3ce89c8f250118084e682f0afd534932ee0266106'

PROP_R44_SHA256 = '0ed0a83833cd351e9ecb1ee53365c44530587292f3a5f7ae202fe7c391e9e9f3'
PROP_R45_SHA256 = '050413d5ff994921d685c70619b77ab5c320cdc2f005ab5e3459072e07eedc57'
PANEL_R44_SHA256 = {
    'etc/displayconfig/display_id_4630946370515662721.xml': 'd046f907d423408939877d7e7a7c7a95b54500838411c184d055585c3fb3627c',
    'etc/displayconfig/display_id_4630946480857061761.xml': 'de3ab8ae5f2ef3d34434926019c2553435403e5e225ad18873fad6633a096685',
}
PANEL_R45_SHA256 = {
    'etc/displayconfig/display_id_4630946370515662721.xml': 'c079ed773bebd979b342ba083ee1f01447eb31d24dc48a7b36736abbf162d23b',
    'etc/displayconfig/display_id_4630946480857061761.xml': 'e6f49748b83d4ad6f4e0d461e8a1c5b6ff5e2582fc306dfad6bfbb84849a8c4b',
}

EXPECTED_MODIFIED_SHA256 = {PROP_PATH: PROP_R45_SHA256, **PANEL_R45_SHA256}
EXPECTED_ADDED_SHA256 = {ABOUT_R45_PATH: ABOUT_R45_SHA256}

_PROP_BEFORE = b'ro.sf.lcd_density=375\n'
_PROP_AFTER = b'ro.sf.lcd_density=459\n'
_PANEL_BEFORE = b'<density>375</density>'
_PANEL_AFTER = b'<density>459</density>'


def _check_sha256(label: str, content: bytes, expected: str) -> None:
    digest = sha256(content).hexdigest()
    if digest != expected:
        raise ValueError(f'{label} SHA-256 {digest} does not match {expected}')


def patch_prop_459(content: bytes) -> bytes:
    """将已校验的 r44 密度属性从 375 改为 459 并校验输出。"""
    _check_sha256(f'r44 product {PROP_PATH}', content, PROP_R44_SHA256)
    if content.count(_PROP_BEFORE) != 1:
        raise ValueError(f'Expected exactly one 375 DPI assignment in {PROP_PATH}')
    candidate = content.replace(_PROP_BEFORE, _PROP_AFTER, 1)
    _check_sha256(f'r45 product {PROP_PATH}', candidate, PROP_R45_SHA256)
    return candidate


def patch_panel_459(path: str, content: bytes) -> bytes:
    """将已校验的 r44 面板密度改为 459 并验证 XML 与输出哈希。"""
    if path not in PANEL_R44_SHA256:
        raise ValueError(f'Unknown r44 panel path: {path}')
    _check_sha256(f'r44 product {path}', content, PANEL_R44_SHA256[path])
    if content.count(_PANEL_BEFORE) != 1:
        raise ValueError(f'Expected exactly one 375 DPI density element in {path}')
    candidate = content.replace(_PANEL_BEFORE, _PANEL_AFTER, 1)
    try:
        ET.fromstring(candidate)
    except ET.ParseError as error:
        raise ValueError(f'Malformed panel XML in {path}: {error}') from error
    _check_sha256(f'r45 product {path}', candidate, PANEL_R45_SHA256[path])
    return candidate


def stage_product(destination: Path) -> None:
    """从 r29 产品归档重放 r33 至 r44 的产品改动，再原子写入 r45 归档。"""
    pins = (
        ('r38 icon mask', WORK / 'r38/icon-mask/MarblePortIconMask.apk', ICON_PATH, ICON_SHA256),
        ('r41 about overlay', WORK / 'r41/about/MarblePortAboutR41.apk', ABOUT_R41_PATH, ABOUT_R41_SHA256),
        ('r42 about overlay', WORK / 'r42/about/MarblePortAboutR42.apk', ABOUT_R42_PATH, ABOUT_R42_SHA256),
        ('r42 systemui overlay', WORK / 'r42/systemui/MarblePortSystemUIR42.apk', SYSUI_R42_PATH, SYSUI_R42_SHA256),
        ('r43 about overlay', WORK / 'r43/about/MarblePortAboutR43.apk', ABOUT_R43_PATH, ABOUT_R43_SHA256),
        ('r44 about overlay', WORK / 'r44/about/MarblePortAboutR44.apk', ABOUT_R44_PATH, ABOUT_R44_SHA256),
        ('r45 about overlay', WORK / 'r45/about/MarblePortAboutR45.apk', ABOUT_R45_PATH, ABOUT_R45_SHA256),
    )
    additions = []
    for label, src, dst, expected_digest in pins:
        payload = src.read_bytes()
        _check_sha256(f'{label} APK', payload, expected_digest)
        additions.append((dst, payload))

    full_transforms = {
        PROP_PATH: lambda value: patch_prop_459(
            patch_prop_375(R38_TRANSFORMS[PROP_PATH](patch_r33_prop(value)))
        ),
        **{
            path: (lambda value, p=path: patch_panel_459(p, patch_panel_375(p, R38_TRANSFORMS[p](value))))
            for path in PANEL_PATHS
        },
    }
    with TemporaryDirectory(dir=destination.parent) as tmp:
        scratch = Path(tmp) / 'product.tar'
        replace_tar_entries(WORK / 'r29/product.tar', scratch, full_transforms)
        with tarfile.open(scratch, 'r') as check_arc:
            existing = {item.name.removeprefix('./') for item in check_arc}
            overlap = {path for path, _ in additions} & existing
            if overlap:
                raise ValueError(f'TAR already contains overlay additions: {sorted(overlap)}')
        with tarfile.open(scratch, 'a', format=tarfile.PAX_FORMAT) as archive:
            for path, payload in additions:
                add(archive, path, BytesIO(payload), len(payload))
        scratch.replace(destination)
