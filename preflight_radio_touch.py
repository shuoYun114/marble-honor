"""从 r58 独立预检后台冻结、无线电重连、双卡 IMS 和双击亮屏组合。"""
import argparse
from functools import partial

import marble_ims_mapping as mapping
import marble_radio_death as phone
import marble_touch_pending as touch
from preflight_freezer_commit import IMAGE, baseline, freezer, run_candidate
from prepare_dsu_r18 import replace_tar_entries
from r47_sim import metadata
from stage_r45_system import _check_source
from stage_r50_system import read

RELEASE = 'radio-touch'
MAPPING_RELEASE = 'radio-touch-ims'


def mapped_tree(data):
    original = read(IMAGE, phone.PATH)
    return mapping.patch_tree(phone.patch_tree(data, original), phone.patch(original))


def system_plan(release=RELEASE):
    if release not in (RELEASE, MAPPING_RELEASE):
        raise ValueError(f'未知组合 {release}')
    transforms, pins = {touch.PATH: touch.patch}, {touch.PATH: touch.TARGET}
    for module in (phone, freezer):
        transforms[module.PATH] = module.patch
        transforms[module.TREE] = lambda data, m=module: m.patch_tree(data, read(IMAGE, m.PATH))
        pins.update({module.PATH: module.TARGET, module.TREE: module.TREE_TARGET})
    if release == MAPPING_RELEASE:
        transforms[phone.PATH] = lambda data: mapping.patch(phone.patch(data))
        transforms[phone.TREE] = mapped_tree
        pins.update({phone.PATH: mapping.TARGET, phone.TREE: mapping.TREE_TARGET})
    if len(pins) != 5:
        raise ValueError('框架或校验树路径重复')
    return transforms, pins


def stage_system(source, destination, *, release=RELEASE):
    if source.resolve() == destination.resolve() or destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    replace_tar_entries(source, destination, system_plan(release)[0])


def check_payloads(image, *, release=RELEASE):
    pins = system_plan(release)[1]
    payloads = {name: read(image, name) for name in pins}
    for name, digest in pins.items():
        _check_source(payloads[name], digest, name)
    for module in (phone, freezer):
        if metadata(payloads[module.PATH]) != payloads[module.TREE]:
            raise ValueError(f'{module.PATH} 与校验树不匹配')


def preflight(release=RELEASE):
    system_plan(release)
    run_candidate(release, partial(stage_system, release=release), partial(check_payloads, release=release))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ims-mapping', action='store_true', help='同时复核非空 IMS 覆盖项的订阅归属')
    preflight(MAPPING_RELEASE if parser.parse_args().ims_mapping else RELEASE)
