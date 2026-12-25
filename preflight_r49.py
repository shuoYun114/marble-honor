"""对 r49 手势版或附带 SIM 容错的组合版做全路径离线检查。"""

import argparse
from functools import partial
import json
import subprocess

from build_dsu import r48_inputs, verify_published_baseline
from inspect_dsu_inputs import verify_image
from preflight_r46 import preflight_system, run_preflight
from prepare_dsu_r18 import WORK
from stage_r45_system import _check_source
from stage_r48_system import PROP, TARGET as PROP_SHA256
from stage_r49_system import RELEASE, SIM_RELEASE, stage_system, system_plan

REPORT = 'c7158d53ef696114f1768ae7f3006b88327e04b54f526c16babd3523a9809696'
SYSTEM_REPORT = 'df104bb296d3cffa328768fb10d03403298b89338c2fe56dbbc543c9a28eaf4f'
SIZE = 7617806336
DIGEST = '85e04e3e28a656317c6e2bb1fba0c4f082a5350c478fb8d4256703d3b432e071'


def expected_report(previous, mounted):
    pins = system_plan(SIM_RELEASE)[1]
    changes = dict(release=SIM_RELEASE, base_paths_verified=34035, added_paths=[],
                   modified_paths=sorted(pins), payload_sha256=pins)
    result = dict(mounted_readback=mounted, bytes=SIZE, sha256=DIGEST,
                  baseline={key: previous[key] for key in ('bytes', 'sha256')})
    return result | (changes if mounted else {'comparison': changes})


def verify_candidate(image):
    report = json.loads((WORK / (SIM_RELEASE + '-preflight/preflight.json')).read_bytes())
    if report != expected_report(baseline()[1]['system_a'], False) or report.get('mounted_readback') is not False:
        raise ValueError('r49-sim 预检结果与基线或补丁不符')
    verify_image(image, SIM_RELEASE, SIZE, DIGEST)
    check_payloads(image, release=SIM_RELEASE)


def baseline():
    path = WORK / 'r48-blur-trial/system-verification.json'
    _check_source(path.read_bytes(), SYSTEM_REPORT, str(path))
    return verify_published_baseline(r48_inputs(), 'r48-blur', REPORT)


def check_payloads(image, *, release=RELEASE):
    for path, expected in (system_plan(release)[1] | {PROP: PROP_SHA256}).items():
        data = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + path, image])
        _check_source(data, expected, path)
        print(f'{path}: {expected}')


def preflight(root, destination, *, release=RELEASE):
    system_plan(release)
    images, verified, _ = baseline()
    preflight_system(root, destination, release, 'r48-blur', images['system'], verified['system_a'],
                     partial(stage_system, release=release), partial(check_payloads, release=release))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sim', action='store_true', help='加入 SIM 读取异常与有限重试补丁')
    run_preflight(SIM_RELEASE if parser.parse_args().sim else RELEASE, preflight)
