"""在指定空闲磁盘的独立目录预检 r55 后的触控和显示修复，无发布操作。"""
import argparse
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from build_dsu import r55_inputs, verify_published_baseline
import marble_sync_bounds as bounds
import marble_touch_serial as gesture
from preflight_r46 import preflight_system
from prepare_dsu_r18 import WORK, replace_tar_entries
from stage_r45_system import _check_source
from stage_r50_system import read

RELEASE = 'touch-sync'
IMAGE = WORK / 'r55-recovery-trial/system.img'
REPORT = '76ff5e75ed6d0ba83fe0b72d75e267032657d7a6afe1a00153078e50d113840c'
SYSTEM_REPORT = 'f410b5dde57bb711f6581ded6a57b445f8f5390b3a4707293458ced790fc215d'


def baseline():
    report = IMAGE.with_name('system-verification.json')
    _check_source(report.read_bytes(), SYSTEM_REPORT, str(report))
    return verify_published_baseline(r55_inputs(), 'r55-recovery', REPORT)


def system_plan(release=RELEASE):
    if release != RELEASE:
        raise ValueError(f'不支持的组合 {release}')
    return ({gesture.PATH: gesture.patch, bounds.PATH: bounds.patch},
            {gesture.PATH: gesture.TARGET, bounds.PATH: bounds.TARGET})


def stage_system(source, destination):
    if source.resolve() == destination.resolve() or destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    replace_tar_entries(source, destination, system_plan()[0])


def check_payloads(image):
    for path,pin in system_plan()[1].items():
        _check_source(read(image,path), pin, path)


def preflight(destination):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    if os.geteuid() == 0 or not destination.parent.is_dir():
        raise ValueError('请用普通用户指定现有临时目录下的新目录')
    if shutil.disk_usage(destination.parent).free < 70 << 30:
        raise OSError('系统分区预检需要 70 GiB 临时空间')
    images, verified, _ = baseline()
    with TemporaryDirectory(dir=destination.parent, prefix='touch-sync-') as tmp:
        preflight_system(Path(tmp), destination, RELEASE, 'r55-recovery', images['system'],
                         verified['system_a'], stage_system, check_payloads)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    preflight(parser.parse_args().destination)
