"""r42 product 分区修复：合入高优先级关于本机 r42 与 SystemUI 灵动岛/状态栏/锁屏数字键静态覆盖包。"""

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

ABOUT_R42_PATH = 'overlay/MarblePortAboutR42.apk'
ABOUT_R42_SHA256 = '2b37316409fd9dc85c2e767e88e005553c5abd57e9621a7989c556f1502fbf57'
SYSUI_R42_PATH = 'overlay/MarblePortSystemUIR42.apk'
SYSUI_R42_SHA256 = '880612d129f99b1d836abbda085268e0a8f4b7c0398fd5672a4bb684f88e9a1e'

EXPECTED_ADDED_SHA256 = {
    ABOUT_R42_PATH: ABOUT_R42_SHA256,
    SYSUI_R42_PATH: SYSUI_R42_SHA256,
}


def stage_product(destination: Path) -> None:
    """基于 r29 product.tar 依次重放 r33+r38+r41 并叠加 r42（About R42 + SystemUI R42 静态 RRO）。"""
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

    # 从 r29 product.tar 完整重放到 r42，保证 375 DPI 与全部静态覆盖包一次性无损落地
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
