"""合并后台冻结恢复、息屏查询、刷新率与快充显示修复。"""
import marble_freezer_recovery as freezer
import marble_idle_sync as sync
from preflight_stability import IMAGE, OLD_TREE, TREE, read
from prepare_dsu_r18 import replace_tar_entries
from r47_sim import metadata
from stage_r45_system import _check_source

RELEASE = 'r53-stability'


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
