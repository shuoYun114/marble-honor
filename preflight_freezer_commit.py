"""只读校验 r58 的 system 基线，独立预检冻结异常修复，不发布 DSU。"""
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import marble_freezer_commit as freezer
import preflight_r58 as base
from preflight_r46 import preflight_system
from prepare_dsu_r18 import replace_tar_entries
from r47_sim import metadata
from stage_r45_system import _check_source
from stage_r50_system import read
from stage_r58_system import MAGIC, MAGIC_PIN

RELEASE = 'freezer-commit'
IMAGE = base.WORK / (base.RELEASE + '-trial/system.img')
SYSTEM_REPORT = 'c78c25b3e29f57208f1bc97ddb5dfeed59dfaa93a885c134d286fb5499189736'


def baseline():
    report = IMAGE.with_name('system-verification.json')
    data = report.read_bytes()
    _check_source(data, SYSTEM_REPORT, str(report))
    record = json.loads(data)
    if (record['bytes'], record['sha256']) != (base.SIZE, base.DIGEST):
        raise ValueError('r58 发布记录与预检基线不一致')
    # preflight_system 在解包前对镜像副本执行完整的大小和 SHA-256 校验。
    return record


def patch_tree(data):
    return freezer.patch_tree(data, read(IMAGE, freezer.PATH))


def system_plan(release=RELEASE):
    if release != RELEASE:
        raise ValueError(f'不支持的冻结候选 {release}')
    return ({freezer.PATH: freezer.patch, freezer.TREE: patch_tree},
            {freezer.PATH: freezer.TARGET, freezer.TREE: freezer.TREE_TARGET})


def stage_system(source, destination):
    if source.resolve() == destination.resolve() or destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    replace_tar_entries(source, destination, system_plan()[0])


def check_payloads(image):
    _check_source(read(image, MAGIC), MAGIC_PIN, MAGIC)
    pins = system_plan()[1]
    payloads = {path: read(image, path) for path in pins}
    for path, digest in pins.items():
        _check_source(payloads[path], digest, path)
    if metadata(payloads[freezer.PATH]) != payloads[freezer.TREE]:
        raise ValueError('候选服务框架与校验树不一致')


def run_candidate(release, stage, check):
    if os.geteuid() == 0 or base.WORK.is_symlink():
        raise ValueError('请以普通用户在本地目录预检')
    destination = base.WORK / (release + '-preflight')
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    # 归档及压缩分阶段释放临时输入。给 mkfs.erofs 的中间文件与回读留出空间。
    if shutil.disk_usage(base.WORK).free < 50 << 30:
        raise OSError('当前 system 预检需要 50 GiB 临时空间')
    with TemporaryDirectory(dir=base.WORK, prefix=release + '-') as tmp:
        preflight_system(Path(tmp), destination, release, base.RELEASE, IMAGE, baseline(), stage, check)


def preflight():
    run_candidate(RELEASE, stage_system, check_payloads)


if __name__ == '__main__':
    preflight()
