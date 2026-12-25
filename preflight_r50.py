"""基于 r49-sim 预检服务框架的配套校验树。"""

import json

from build_dsu import r49_inputs, verify_published_baseline
from inspect_dsu_inputs import verify_image
from preflight_r46 import preflight_system, run_preflight
from prepare_dsu_r18 import WORK
from stage_r45_system import _check_source
from stage_r50_system import RELEASE, check_payloads, stage_system, system_plan

REPORT = '0cc1fa5c2946a09542e22a82178dbbae5b5b4274e43aafad5017573f6636ff94'
SYSTEM_REPORT = '76be9e105d7479cc868e30c6b5e2b941f62f41259b3303f76d7e2c7f3c47e0c1'
SIZE = 7617810432
DIGEST = 'b7f1652e47c7ce52c86c4b7e2d3c688e4e00b30dbc67665971db7bc99baec707'


def expected_report(previous, mounted):
    pins = system_plan()[1]
    changes = dict(release=RELEASE, base_paths_verified=34035, added_paths=[],
                   modified_paths=sorted(pins), payload_sha256=pins)
    result = dict(mounted_readback=mounted, bytes=SIZE, sha256=DIGEST,
                  baseline={key: previous[key] for key in ('bytes', 'sha256')})
    return result | (changes if mounted else {'comparison': changes})


def verify_candidate(image):
    record = json.loads((WORK / (RELEASE + '-preflight/preflight.json')).read_bytes())
    if record != expected_report(baseline()[1]['system_a'], False) or record.get('mounted_readback') is not False:
        raise ValueError('r50-tree 预检报告与基线或补丁不符')
    verify_image(image, RELEASE, SIZE, DIGEST)
    check_payloads(image)


def baseline():
    path = WORK / 'r49-sim-trial/system-verification.json'
    _check_source(path.read_bytes(), SYSTEM_REPORT, str(path))
    return verify_published_baseline(r49_inputs(), 'r49-sim', REPORT)


def preflight(root, destination, *, release=RELEASE):
    system_plan(release)
    images, verified, _ = baseline()
    preflight_system(root, destination, release, 'r49-sim', images['system'], verified['system_a'],
                     stage_system, check_payloads)


if __name__ == '__main__':
    run_preflight(RELEASE, preflight)
