"""基于 r55 发布基线，使用 Linux 分区保存本轮预检、试装镜像和校验记录。"""
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from inspect_dsu_inputs import verify_image
from preflight_touch_sync import baseline
from preflight_r46 import preflight_system
from stage_r56_system import RELEASE, check_payloads, stage_system, system_plan

WORK = Path(__file__).resolve().parent / 'linux-dsu'
SIZE = 7617863680
DIGEST = '3a303371c9849b75bc4cfeda9fef7f881d57a82dbdfef4285bc9e56040afe0b6'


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
        raise ValueError('组合预检报告与基线或补丁不符')
    verify_image(image, RELEASE, SIZE, DIGEST)
    check_payloads(image)


def preflight():
    if os.geteuid() == 0 or WORK.is_symlink():
        raise ValueError('请以普通用户在本地目录预检')
    WORK.mkdir(exist_ok=True)
    destination = WORK / (RELEASE + '-preflight')
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    if shutil.disk_usage(WORK).free < 70 << 30:
        raise OSError('系统分区预检需要 70 GiB 临时空间')
    images, verified, _ = baseline()
    with TemporaryDirectory(dir=WORK, prefix='marble-r56-') as tmp:
        preflight_system(Path(tmp), destination, RELEASE, 'r55-recovery', images['system'],
                         verified['system_a'], stage_system, check_payloads)


if __name__ == '__main__':
    preflight()
