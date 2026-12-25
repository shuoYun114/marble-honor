"""双击恢复、头像任务进度、刷新率与快充显示的组合候选。"""
import marble_avatar as avatar
import marble_sync as sync
import marble_touch as touch
from prepare_dsu_r18 import WORK, replace_tar_entries
from r47_sim import metadata
from stage_r45_system import _check_source
from stage_r50_system import PATH as TREE, TARGET as OLD_TREE, read

RELEASE = 'r52-daily'
IMAGE = WORK / 'r51-card-trial/system.img'
NEW_TREE = 'e94cdd9d9eb2fbf089c39a4fc811435aff915de2e5a9f76e493350a845d1479d'
FIXES = (touch, avatar, sync)


def patch_tree(data):
    _check_source(data, OLD_TREE, TREE)
    jar = read(IMAGE, avatar.PATH)
    if metadata(jar) != data:
        raise ValueError('r51 服务框架与原始树不匹配')
    result = metadata(avatar.patch(jar))
    _check_source(result, NEW_TREE, TREE)
    return result


def system_plan(release=RELEASE):
    if release != RELEASE:
        raise ValueError(f'未知组合候选 {release}')
    transforms = {fix.PATH: fix.patch for fix in FIXES}
    pins = {fix.PATH: fix.TARGET for fix in FIXES}
    return transforms | {TREE: patch_tree}, pins | {TREE: NEW_TREE}


def stage_system(source, destination):
    if source.resolve() == destination.resolve():
        raise ValueError('不得覆写原始系统归档')
    replace_tar_entries(source, destination, system_plan()[0])


def check_payloads(image):
    payloads = {path: read(image, path) for path in system_plan()[1]}
    for path, pin in system_plan()[1].items():
        _check_source(payloads[path], pin, path)
    if metadata(payloads[avatar.PATH]) != payloads[TREE]:
        raise ValueError('服务框架和校验树不匹配')
