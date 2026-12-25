"""r50 只更新 services.jar 对应的无盐 SHA-256 校验树。"""

import subprocess

from prepare_dsu_r18 import WORK, replace_tar_entries
from r47_avatar import PATH as JAR, TARGET as JAR_SHA256
from r47_sim import META, metadata
from stage_r45_system import _check_source

RELEASE = 'r50-tree'
PATH = JAR + META
SOURCE = '0d31490335d415c6880b75bd17a87b4c323f0c19340d4fde94d2c4f2dce122d9'
TARGET = '181aa3fa9c3a297d55f4527c1917903684f6a202470d4b67ced2fdd007139b8b'
IMAGE = WORK / 'r49-sim-trial/system.img'


def read(image, path):
    return subprocess.check_output(['dump.erofs', '--cat', '--path=/' + path, image])


def check_jar(data):
    _check_source(data, JAR_SHA256, JAR)
    return data


def patch_tree(content):
    _check_source(content, SOURCE, PATH)
    result = metadata(check_jar(read(IMAGE, JAR)))
    _check_source(result, TARGET, PATH)
    return result


def system_plan(release=RELEASE):
    if release != RELEASE:
        raise ValueError(f'未知 r50 候选 {release}')
    return {PATH: patch_tree}, {PATH: TARGET}


def stage_system(source, destination):
    if source.resolve() == destination.resolve():
        raise ValueError('不得覆写 r49 基线')
    replace_tar_entries(source, destination, {JAR: check_jar, PATH: patch_tree})


def check_payloads(image):
    jar = check_jar(read(image, JAR))
    tree = read(image, PATH)
    _check_source(tree, TARGET, PATH)
    if metadata(jar) != tree:
        raise ValueError('services.jar 与校验树不一致')
