"""从 r45 系统归档制作 r46，保留其他文件和原始元数据。"""

from hashlib import sha256
from pathlib import Path
import subprocess

from prepare_dsu_r18 import replace_tar_entries
import r46_doubletap
import r46_freezer
import r46_nfc
import r46_power
import r46_profile


PATCHES = {
    **r46_nfc.PATCHES,
    **r46_doubletap.PATCHES,
    **r46_freezer.PATCHES,
    **r46_power.PATCHES,
    **r46_profile.PATCHES,
}
TRANSFORMS = {path: patch for path, (_, _, patch) in PATCHES.items()}
EXPECTED_MODIFIED_SHA256 = {path: target for path, (_, target, _) in PATCHES.items()}


def system_plan(release='r46'):
    if release == 'r46':
        return TRANSFORMS, EXPECTED_MODIFIED_SHA256
    if release not in ('r46-avatar', 'r46-compat'):
        raise ValueError(f'未知 r46 候选：{release}')
    import r46_avatar
    transforms = {**TRANSFORMS, r46_avatar.PATH: r46_avatar.patch_avatar}
    pins = {**EXPECTED_MODIFIED_SHA256, r46_avatar.PATH: r46_avatar.TARGET}
    if release == 'r46-compat':
        import r46_boot
        transforms[r46_boot.PATH] = r46_boot.patch_video
        pins[r46_boot.PATH] = r46_boot.TARGET
    return transforms, pins


def stage_system(source: Path, destination: Path, *, release='r46') -> None:
    transforms, _ = system_plan(release)
    replace_tar_entries(source, destination, transforms)


def check_payloads(image: Path, *, release='r46') -> None:
    """独立抽检镜像内容，不能替代全路径挂载校验。"""
    _, pins = system_plan(release)
    if release == 'r46-compat':
        import r46_boot
        r46_boot.check_companions(image)
    for path, expected in pins.items():
        data = subprocess.check_output(['dump.erofs', '--cat', f'--path=/{path}', image])
        if sha256(data).hexdigest() != expected:
            raise ValueError(f'r46 镜像内 {path} SHA-256 不匹配')
        print(f'{path}: {expected}')
