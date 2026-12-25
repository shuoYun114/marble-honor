"""基于已回读的 r52 组合预检后台冻结和状态同步。此入口不发布 ZIP。"""
import marble_freezer_toggle as freezer
import marble_sync_state as sync
from build_dsu import r52_inputs, verify_published_baseline
from preflight_r46 import preflight_system, run_preflight
from prepare_dsu_r18 import WORK, replace_tar_entries
from r47_sim import metadata
from stage_r45_system import _check_source
from stage_r50_system import PATH as TREE, read
from stage_r52_system import NEW_TREE as OLD_TREE

RELEASE = 'daily-stability'
IMAGE = WORK / 'r52-daily-trial/system.img'
REPORT = '68d3054ac78d7576fe7bbd7bb237a417ac1ced7b51eb3acd49167e31b16c8107'
SYSTEM_REPORT = 'c618691ee799130e24b01a4f99b24aa89a5615df20519b1c7e0244f37a26feab'


def baseline():
    path = IMAGE.with_name('system-verification.json')
    _check_source(path.read_bytes(), SYSTEM_REPORT, str(path))
    return verify_published_baseline(r52_inputs(), 'r52-daily', REPORT)


def patch_tree(data):
    _check_source(data, OLD_TREE, TREE)
    jar = read(IMAGE, freezer.PATH)
    if metadata(jar) != data:
        raise ValueError('r52 服务框架与校验树不匹配')
    result = metadata(freezer.patch(jar))
    _check_source(result, freezer.TREE_TARGET, TREE)
    return result


def system_plan(release=RELEASE):
    if release != RELEASE:
        raise ValueError(f'未知组合候选 {release}')
    return ({freezer.PATH: freezer.patch, TREE: patch_tree, sync.PATH: sync.patch},
            {freezer.PATH: freezer.TARGET, TREE: freezer.TREE_TARGET, sync.PATH: sync.TARGET})


def stage_system(source, destination):
    if source.resolve() == destination.resolve() or destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    replace_tar_entries(source, destination, system_plan()[0])


def check_payloads(image):
    pins = system_plan()[1]
    payloads = {path: read(image, path) for path in pins}
    for path, digest in pins.items():
        _check_source(payloads[path], digest, path)
    if metadata(payloads[freezer.PATH]) != payloads[TREE]:
        raise ValueError('候选服务框架与校验树不匹配')


def preflight(root, destination, *, release=RELEASE):
    system_plan(release)
    images, verified, _ = baseline()
    preflight_system(root, destination, release, 'r52-daily', images['system'], verified['system_a'],
                     stage_system, check_payloads)


if __name__ == '__main__':
    run_preflight(RELEASE, preflight)
