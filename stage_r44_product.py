"""r44 product 分区修复：合入高优先级关于本机 r44 静态覆盖包，保留 r43 全部静态覆盖包与 375 DPI。"""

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
from stage_r43_product import (
    ABOUT_R43_PATH,
    ABOUT_R43_SHA256,
)

ABOUT_R44_PATH = 'overlay/MarblePortAboutR44.apk'
ABOUT_R44_SHA256 = '6c16edc9e84eb0c1bb67c756dcd42c7043402d50875580673113338ec95b6b1b'

EXPECTED_ADDED_SHA256 = {
    ABOUT_R44_PATH: ABOUT_R44_SHA256,
}


def stage_product(destination: Path) -> None:
    """基于 r29 product.tar 依次重放 r33+r38+r41+r42+r43 并叠加 r44（About R44 静态 RRO）。"""
    pins = (
        ('r38 icon mask', WORK / 'r38/icon-mask/MarblePortIconMask.apk', ICON_PATH, ICON_SHA256),
        ('r41 about overlay', WORK / 'r41/about/MarblePortAboutR41.apk', ABOUT_R41_PATH, ABOUT_R41_SHA256),
        ('r42 about overlay', WORK / 'r42/about/MarblePortAboutR42.apk', ABOUT_R42_PATH, ABOUT_R42_SHA256),
        ('r42 systemui overlay', WORK / 'r42/systemui/MarblePortSystemUIR42.apk', SYSUI_R42_PATH, SYSUI_R42_SHA256),
        ('r43 about overlay', WORK / 'r43/about/MarblePortAboutR43.apk', ABOUT_R43_PATH, ABOUT_R43_SHA256),
        ('r44 about overlay', WORK / 'r44/about/MarblePortAboutR44.apk', ABOUT_R44_PATH, ABOUT_R44_SHA256),
    )
    additions = []
    for label, src, dst, expected_digest in pins:
        payload = src.read_bytes()
        if sha256(payload).hexdigest() != expected_digest:
            raise ValueError(f'{label} APK does not match the signed release pin')
        additions.append((dst, payload))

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
            overlap = {path for path, _ in additions} & existing
            if overlap:
                raise ValueError(f'TAR already contains overlay additions: {sorted(overlap)}')
        with tarfile.open(scratch, 'a', format=tarfile.PAX_FORMAT) as archive:
            for path, payload in additions:
                add(archive, path, BytesIO(payload), len(payload))
        scratch.replace(destination)
