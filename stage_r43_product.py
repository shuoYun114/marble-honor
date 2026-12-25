"""r43 product 分区修复：合入高优先级关于本机 r43 静态覆盖包，保留 r42 全部静态覆盖包与 375 DPI。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory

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

ABOUT_R43_PATH = 'overlay/MarblePortAboutR43.apk'
ABOUT_R43_SHA256 = '1be51f85716277695dfaf19f99b324059bcf30fcc97c8765a3a591bed0cb8631'

EXPECTED_ADDED_SHA256 = {
    ABOUT_R43_PATH: ABOUT_R43_SHA256,
}


def stage_product(destination: Path) -> None:
    """基于 r29 product.tar 依次重放 r33+r38+r41+r42 并叠加 r43（About R43 静态 RRO）。"""
    icon = (WORK / 'r38/icon-mask/MarblePortIconMask.apk').read_bytes()
    if sha256(icon).hexdigest() != ICON_SHA256:
        raise ValueError('r38 icon mask APK does not match the signed release pin')
    about_r41 = (WORK / 'r41/about/MarblePortAboutR41.apk').read_bytes()
    if sha256(about_r41).hexdigest() != ABOUT_R41_SHA256:
        raise ValueError('r41 about overlay APK does not match the signed release pin')
    about_r42 = (WORK / 'r42/about/MarblePortAboutR42.apk').read_bytes()
    if sha256(about_r42).hexdigest() != ABOUT_R42_SHA256:
        raise ValueError('r42 about overlay APK does not match the signed release pin')
    sysui_r42 = (WORK / 'r42/systemui/MarblePortSystemUIR42.apk').read_bytes()
    if sha256(sysui_r42).hexdigest() != SYSUI_R42_SHA256:
        raise ValueError('r42 systemui overlay APK does not match the signed release pin')
    about_r43 = (WORK / 'r43/about/MarblePortAboutR43.apk').read_bytes()
    if sha256(about_r43).hexdigest() != ABOUT_R43_SHA256:
        raise ValueError('r43 about overlay APK does not match the signed release pin')

    full_transforms = {
        PROP_PATH: lambda value: patch_prop_375(R38_TRANSFORMS[PROP_PATH](patch_r33_prop(value))),
        **{
            path: (lambda value, p=path: patch_panel_375(p, R38_TRANSFORMS[p](value)))
            for path in PANEL_PATHS
        },
    }
    additions = (
        (ICON_PATH, icon),
        (ABOUT_R41_PATH, about_r41),
        (ABOUT_R42_PATH, about_r42),
        (SYSUI_R42_PATH, sysui_r42),
        (ABOUT_R43_PATH, about_r43),
    )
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
