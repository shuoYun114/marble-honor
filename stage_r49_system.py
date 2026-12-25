"""r49 保留单独的手势候选，可另选有限读卡重试。"""

from prepare_dsu_r18 import replace_tar_entries
from r49_doubletap import PATH, TARGET, patch

RELEASE = 'r49-touch'
SIM_RELEASE = 'r49-sim'


def system_plan(release=RELEASE):
    transforms, pins = {PATH: patch}, {PATH: TARGET}
    if release == SIM_RELEASE:
        import r49_sim_retry as retry
        transforms[retry.SIM] = retry.patch
        transforms[retry.SIM + retry.META] = retry.patch_meta
        pins.update(retry.PINS)
    elif release != RELEASE:
        raise ValueError(f'未知 r49 候选 {release}')
    return transforms, pins


def stage_system(source, destination, *, release=RELEASE):
    if source.resolve() == destination.resolve():
        raise ValueError('不得覆写 r48-blur 基线')
    replace_tar_entries(source, destination, system_plan(release)[0])
