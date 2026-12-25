"""基于 r53 预检亮度、双击、刷新率及充电显示组合，不含电话试验补丁。"""
from build_dsu import r53_inputs, verify_published_baseline
import marble_brightness_owner as light
import marble_charge_reply as sync
import marble_touch_guard as touch
from preflight_r46 import preflight_system, run_preflight
from prepare_dsu_r18 import WORK, replace_tar_entries
from stage_r45_system import _check_source
from stage_r50_system import read

RELEASE = 'display-recovery'
IMAGE = WORK / 'r53-stability-trial/system.img'
REPORT = 'af5f097cf4ac68968290138f9bdb92188178f638b4e2f87f82f6fb8839a5966c'
SYSTEM_REPORT = '2c79894b57a9d9d5ed435480672062beda512d933a9035e5f6269207dfb6f7f0'


def baseline():
    report = IMAGE.with_name('system-verification.json')
    _check_source(report.read_bytes(), SYSTEM_REPORT, str(report))
    return verify_published_baseline(r53_inputs(), 'r53-stability', REPORT)


def patch_magic(data):
    return light.patch(touch.patch(data))


def system_plan(release=RELEASE):
    if release != RELEASE or light.SOURCE != touch.TARGET or light.PATH != touch.PATH:
        raise ValueError(f'不支持的显示与触控组合 {release}')
    return ({light.PATH: patch_magic, sync.PATH: sync.patch},
            {light.PATH: light.TARGET, sync.PATH: sync.TARGET})


def stage_system(source, destination):
    if source.resolve() == destination.resolve() or destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    replace_tar_entries(source, destination, system_plan()[0])


def check_payloads(image):
    for path, digest in system_plan()[1].items():
        _check_source(read(image, path), digest, path)


def preflight(root, destination, *, release=RELEASE):
    system_plan(release)
    images, verified, _ = baseline()
    preflight_system(root, destination, release, 'r53-stability', images['system'], verified['system_a'],
                     stage_system, check_payloads)


if __name__ == '__main__':
    run_preflight(RELEASE, preflight)
