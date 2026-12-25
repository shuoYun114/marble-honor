"""以 r54 为基线预检双卡电话框架与两份校验树，不发布新包。"""
from functools import partial

from build_dsu import r54_inputs, verify_published_baseline
import marble_card_lifecycle as card
import marble_radio_binding as radio
from preflight_r46 import preflight_system, run_preflight
from prepare_dsu_r18 import WORK, replace_tar_entries
from r47_sim import metadata
from stage_r45_system import _check_source
from stage_r50_system import read

RELEASE = 'radio-recovery'
IMAGE = WORK / 'r54-display-trial/system.img'
REPORT = '759ee4a62bff6db2bdecb8d6ec672ceebdd329f480ab4cbb2b68cc9731f210c2'
SYSTEM_REPORT = '45c48d300017be2f582f223559b62f41abb15541d07c0cebfb985ae206e174de'
MODULES = (radio, card)


def baseline():
    report = IMAGE.with_name('system-verification.json')
    _check_source(report.read_bytes(), SYSTEM_REPORT, str(report))
    return verify_published_baseline(r54_inputs(), 'r54-display', REPORT)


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


def preflight(root, destination, *, release=RELEASE):
    system_plan(release)
    images, verified, _ = baseline()
    preflight_system(root, destination, release, 'r54-display', images['system'], verified['system_a'],
                     stage_system, check_payloads)


if __name__ == '__main__':
    run_preflight(RELEASE, preflight)
