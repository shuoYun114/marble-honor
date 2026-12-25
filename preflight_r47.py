"""从已交付的 r46-compat 测试包预检 r47 系统分区，不覆盖 r46。"""

import argparse
from functools import partial
import json
from pathlib import Path
import subprocess

from build_dsu import r47_baseline
from inspect_dsu_inputs import verify_image
from preflight_r46 import preflight_system, run_preflight
from prepare_dsu_r18 import WORK
from stage_r45_system import _check_source
from stage_r47_system import stage_system, system_plan

RELEASE = 'r47-window'
SIZE = 7617806336
DIGEST = '63fb698f553758800aedf04e3b58800d57f76f47fcae437b01e926f3357b73a1'


def expected_report(baseline, mounted):
    pins = system_plan(RELEASE)[1]
    changes = dict(release=RELEASE, base_paths_verified=34035, added_paths=[],
                   modified_paths=sorted(pins), payload_sha256=pins)
    result = dict(mounted_readback=mounted, bytes=SIZE, sha256=DIGEST,
                  baseline={key: baseline[key] for key in ('bytes', 'sha256')})
    return result | (changes if mounted else {'comparison': changes})


def verify_candidate(image: Path):
    report = json.loads((WORK / (RELEASE + '-preflight') / 'preflight.json').read_bytes())
    if report != expected_report(r47_baseline()[1]['system_a'], False):
        raise ValueError('r47-window 预检报告与基线或当前补丁不一致')
    verify_image(image, RELEASE, SIZE, DIGEST)
    check_payloads(image, release=RELEASE)


def check_payloads(image, *, release='r47'):
    for path, expected in system_plan(release)[1].items():
        data = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + path, image])
        _check_source(data, expected, path)
        print(f'{path}: {expected}')


def preflight(root, destination, *, release='r47'):
    system_plan(release)
    images, verified, _ = r47_baseline()
    preflight_system(root, destination, release, 'r46-compat', images['system'], verified['system_a'],
                     partial(stage_system, release=release), partial(check_payloads, release=release))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    variants = parser.add_mutually_exclusive_group()
    variants.add_argument('--touch', dest='release', action='store_const', const='r47-touch', help='同步双击亮屏开关')
    variants.add_argument('--sim', dest='release', action='store_const', const='r47-sim', help='双击及标准 SIM 文件读取')
    variants.add_argument('--window', dest='release', action='store_const', const='r47-window', help='在 SIM 版上增加头像任务观察窗口')
    run_preflight(parser.parse_args().release or 'r47', preflight)
