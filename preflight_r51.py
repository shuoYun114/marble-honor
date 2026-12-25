"""以已发布的 r50 为基线，仅生成独立读卡预检镜像。"""

import json

from build_dsu import r50_inputs, verify_published_baseline
from inspect_dsu_inputs import verify_image
from preflight_r46 import preflight_system, run_preflight
from prepare_dsu_r18 import WORK
from stage_r45_system import _check_source
from stage_r51_system import RELEASE, check_payloads, stage_system, system_plan

REPORT = '18d23753aa6ca6b59e6acf44dff611881e5fb243fe5f48994399a5464f54fc1f'
SYSTEM_REPORT = '40bd71508cbaaf24f032528dae3aa674ff5209c965d6e3c343a1ca174f252d33'
SIZE = 7617810432
DIGEST = '96b754e8944dad09e6fbcb1c68d370205c8b29d91e454249378397ddd2d5a4de'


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
        raise ValueError('r51-card 预检报告与基线或补丁不符')
    verify_image(image, RELEASE, SIZE, DIGEST)
    check_payloads(image)


def baseline():
    path = WORK / 'r50-tree-trial/system-verification.json'
    _check_source(path.read_bytes(), SYSTEM_REPORT, str(path))
    return verify_published_baseline(r50_inputs(), 'r50-tree', REPORT)


def preflight(root, destination, *, release=RELEASE):
    system_plan(release)
    images, verified, _ = baseline()
    preflight_system(root, destination, release, 'r50-tree', images['system'], verified['system_a'],
                     stage_system, check_payloads)


if __name__ == '__main__':
    run_preflight(RELEASE, preflight)
