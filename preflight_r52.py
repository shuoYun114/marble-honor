"""从 r51 已验证镜像重建合并候选。"""
import json

from build_dsu import r51_inputs, verify_published_baseline
from inspect_dsu_inputs import verify_image
from preflight_r46 import preflight_system, run_preflight
from prepare_dsu_r18 import WORK
from stage_r45_system import _check_source
from stage_r52_system import RELEASE, check_payloads, stage_system, system_plan

REPORT = '5aa28cbe8e7d48dc89ed046c70497d51a6b35d4f634268806aaa01dcb2e0f18c'
SYSTEM_REPORT = '00dd94092bc3d219c4069e7fc7e2960a0a78e38aaf2b2dd77bc61f663ed1aafe'
SIZE = 7617818624
DIGEST = 'a3e6e2cb2aa8d3b8b18ae5b557a9cdaca5624edfab3d99d59db0a11c59c7f7f6'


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


def baseline():
    path = WORK / 'r51-card-trial/system-verification.json'
    _check_source(path.read_bytes(), SYSTEM_REPORT, str(path))
    return verify_published_baseline(r51_inputs(), 'r51-card', REPORT)


def preflight(root, destination, *, release=RELEASE):
    system_plan(release)
    images, verified, _ = baseline()
    preflight_system(root, destination, release, 'r51-card', images['system'], verified['system_a'],
                     stage_system, check_payloads)


if __name__ == '__main__':
    run_preflight(RELEASE, preflight)
