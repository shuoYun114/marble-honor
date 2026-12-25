"""r57 上的冻结消息排期、冻结失败回滚和原有电话框架 TEST-API 标记恢复。"""
from functools import partial

from build_dsu import r57_inputs, verify_published_baseline
import marble_freezer_serial as freezer
from marble_phone_metadata import radio, card
from marble_touch_serial import PATH as MAGIC, TARGET as MAGIC_PIN
from preflight_r57 import WORK
from prepare_dsu_r18 import replace_tar_entries
from r47_sim import metadata
from stage_r45_system import _check_source
from stage_r50_system import read

RELEASE = 'r58-background'
IMAGE = WORK / 'r57-carrier-trial/system.img'
REPORT = '469313f41c47dd322b4bb2d2871e6c175b1f0386207c8f728efd230f98119f11'
SYSTEM_REPORT = '158fce698a685eec054219800c8a62d159cd1822a74d12e1a735858063121444'
MODULES = (freezer, radio, card)


def baseline():
    report = IMAGE.with_name('system-verification.json')
    _check_source(report.read_bytes(), SYSTEM_REPORT, str(report))
    return verify_published_baseline(r57_inputs(), 'r57-carrier', REPORT, directory=WORK / 'DSU')


def patch_tree(module, data):
    return module.patch_tree(data, read(IMAGE, module.PATH))


def system_plan(release=RELEASE):
    if release != RELEASE:
        raise ValueError(f'不支持的后台组合 {release}')
    transforms, pins = {}, {}
    for m in MODULES:
        transforms.update({m.PATH: m.patch, m.TREE: partial(patch_tree, m)})
        pins.update({m.PATH: m.TARGET, m.TREE: m.TREE_TARGET})
    if len(pins) != 6:
        raise ValueError('框架或校验树路径重复')
    return transforms, pins


def stage_system(source, destination):
    if source.resolve() == destination.resolve() or destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    replace_tar_entries(source, destination, system_plan()[0])


def check_payloads(image):
    # 返回码含义依赖这个版本的 HnFreezerController。
    _check_source(read(image, MAGIC), MAGIC_PIN, MAGIC)
    pins = system_plan()[1]
    payloads = {path: read(image, path) for path in pins}
    for path, digest in pins.items():
        _check_source(payloads[path], digest, path)
    for m in MODULES:
        if metadata(payloads[m.PATH]) != payloads[m.TREE]:
            raise ValueError(f'{m.PATH} 与校验树不匹配')
