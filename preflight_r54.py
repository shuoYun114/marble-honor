"""基于 r53 已发布的镜像预检组合修复。"""
import json
from inspect_dsu_inputs import verify_image
from preflight_display import baseline
from preflight_r46 import preflight_system, run_preflight
from prepare_dsu_r18 import WORK
from stage_r54_system import RELEASE, check_payloads, stage_system, system_plan


SIZE = 7617835008
DIGEST = 'bf550222df165b1673465385602bbf8515c90c565bc7823ff712afce4e352d53'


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
        raise ValueError('合并预检报告与基线或补丁不符')
    verify_image(image, RELEASE, SIZE, DIGEST)
    check_payloads(image)


def preflight(root, destination, *, release=RELEASE):
    system_plan(release)
    images, verified, _ = baseline()
    preflight_system(root, destination, release, 'r53-stability', images['system'], verified['system_a'],
                     stage_system, check_payloads)


if __name__ == '__main__':
    run_preflight(RELEASE, preflight)
