"""r56 上的特殊文件重读、读卡错误回调与 IMS 初始化恢复。"""
from functools import partial

from build_dsu import r56_inputs, verify_published_baseline
import marble_carrier_reload as card
import marble_telephony_recovery as radio
from preflight_r56 import WORK
from prepare_dsu_r18 import replace_tar_entries
from r47_sim import metadata
from stage_r45_system import _check_source
from stage_r50_system import read

RELEASE = 'r57-carrier'
IMAGE = WORK / 'r56-touch-trial/system.img'
REPORT = '3a5d171696ee3855c6fcc1637eff5fedd705771790e09005450443f2e29b1878'
SYSTEM_REPORT = '9a5885f962282e7ba5a4b5b8e867c5e84228bddcf91dce0224176e57d9c77d7b'
MODULES = (radio, card)


def baseline():
    report = IMAGE.with_name('system-verification.json')
    _check_source(report.read_bytes(), SYSTEM_REPORT, str(report))
    return verify_published_baseline(r56_inputs(), 'r56-touch', REPORT, directory=WORK / 'DSU')


def patch_tree(module, data):
    return module.patch_tree(data, read(IMAGE, module.PATH))


def system_plan(release=RELEASE):
    if release != RELEASE:
        raise ValueError(f'不支持的电话组合 {release}')
    transforms, pins = {}, {}
    for m in MODULES:
        transforms.update({m.PATH: m.patch, m.TREE: partial(patch_tree, m)})
        pins.update({m.PATH: m.TARGET, m.TREE: m.TREE_TARGET})
    if len(pins) != 4:
        raise ValueError('电话框架或校验树路径重复')
    return transforms, pins


def stage_system(source, destination):
    if source.resolve() == destination.resolve() or destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    replace_tar_entries(source, destination, system_plan()[0])


def check_payloads(image):
    pins = system_plan()[1]
    payloads = {path: read(image, path) for path in pins}
    for path, digest in pins.items():
        _check_source(payloads[path], digest, path)
    for m in MODULES:
        if metadata(payloads[m.PATH]) != payloads[m.TREE]:
            raise ValueError(f'{m.PATH} 与校验树不匹配')
