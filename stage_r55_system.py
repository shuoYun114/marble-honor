"""合并 r54 之后的双卡注册与读卡恢复、快充显示和刷新率独立轮询。"""
import marble_sync_workers as workers
import preflight_radio as phone
from preflight_radio import IMAGE, read
from prepare_dsu_r18 import replace_tar_entries
from stage_r45_system import _check_source

RELEASE = 'r55-recovery'


def system_plan(release=RELEASE):
    if release != RELEASE:
        raise ValueError(f'不支持的组合 {release}')
    transforms, pins = phone.system_plan()
    return (transforms | {workers.PATH: workers.patch, workers.RC: workers.patch_rc},
            pins | {workers.PATH: workers.TARGET, workers.RC: workers.RC_TARGET})


def stage_system(source, destination):
    if source.resolve() == destination.resolve() or destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    replace_tar_entries(source, destination, system_plan()[0])


def check_payloads(image):
    phone.check_payloads(image)
    for path in (workers.PATH, workers.RC):
        _check_source(read(image, path), system_plan()[1][path], path)
