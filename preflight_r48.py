"""从已挂载校验的 r47-window 构建独立的视图模糊预检镜像。"""

from hashlib import sha256
import json
import subprocess

from build_dsu import r47_inputs, verify_published_baseline
from inspect_dsu_inputs import verify_image
from preflight_r46 import preflight_system, run_preflight
from prepare_dsu_r18 import WORK, AGP_PATH
from stage_r45_system import _check_source
from stage_r48_system import AGP_SHA256, PROP, RELEASE, TARGET, stage_system


REPORT = '7ee2021374cfb5882ab56ad8dfaeb550ed3892b6d9d333f4b50a05013842a36d'
SYSTEM_REPORT = 'd8be40a42dbd931baafe98c9d10beb8b748da332c005f49288725c28bdb135db'
SYSTEM_UI = 'system/priv-app/SystemUI/SystemUI.apk'
SYSTEM_UI_SHA256 = '4fb28153c2c3e87cd64932b87a5f29645684d37b45d8023e20645a1bcd96755b'
SIZE = 7617806336
DIGEST = '7274634f0f9a858c9fe3bc44bfca01b40cab76521122f95ea5e345649173bbb2'


def expected_report(previous, mounted):
    changes = dict(release=RELEASE, base_paths_verified=34035, added_paths=[],
                   modified_paths=[PROP], payload_sha256={PROP: TARGET})
    result = dict(mounted_readback=mounted, bytes=SIZE, sha256=DIGEST,
                  baseline={key: previous[key] for key in ('bytes', 'sha256')})
    return result | (changes if mounted else {'comparison': changes})


def verify_candidate(image):
    report = json.loads((WORK / (RELEASE + '-preflight/preflight.json')).read_bytes())
    if report != expected_report(baseline()[1]['system_a'], False) or report.get('mounted_readback') is not False:
        raise ValueError('r48-blur 预检结果与基线或补丁不符')
    verify_image(image, RELEASE, SIZE, DIGEST)
    check_payloads(image)


def baseline():
    report = WORK / 'r47-window-trial/system-verification.json'
    if sha256(report.read_bytes()).hexdigest() != SYSTEM_REPORT:
        raise ValueError('r47-window 挂载回读报告摘要不匹配')
    return verify_published_baseline(r47_inputs(), 'r47-window', REPORT)


def check_payloads(image):
    for path, expected in ((PROP, TARGET), (AGP_PATH, AGP_SHA256), (SYSTEM_UI, SYSTEM_UI_SHA256)):
        data = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + path, image])
        _check_source(data, expected, path)
        print(f'{path}: {expected}')


def preflight(root, destination, *, release=RELEASE):
    if release != RELEASE:
        raise ValueError(f'未知 r48 候选 {release}')
    images, verified, _ = baseline()
    preflight_system(root, destination, release, 'r47-window', images['system'], verified['system_a'],
                     stage_system, check_payloads)


if __name__ == '__main__':
    run_preflight(RELEASE, preflight)
