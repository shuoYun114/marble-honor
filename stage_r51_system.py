"""r51 单独预检。仅为已登记 SIM 且没有 CDMA 记录的卡槽处理卡型提示冲突。"""

from hashlib import sha1
from struct import pack_into
from zlib import adler32

from prepare_dsu_r18 import WORK, replace_tar_entries
from r46_jar import replace_stored_dex
from r47_sim import EXT, META, TARGETS, metadata
from stage_r45_system import _check_source
from stage_r50_system import read

RELEASE = 'r51-card'
IMAGE = WORK / 'r50-tree-trial/system.img'
TREE = EXT + META
DEX = 'a7cff0fcca7048e7160bf8117e8fcdf06a4df9d58781b330251341d097f30033'
NEW_DEX = '9fad3216c4c5b199a3b7d237a97b595556839f4b26a2d0e1b37fd4233a7a67c8'
PINS = {
    EXT: '50996c19d46b5c3268305d2139d6343634cd04cbab1e1a08b4d3657df3dbdc6b',
    TREE: '3392ad887ef6114df0005da3282e694ef66f2160cc646d37639c0cf73272266b',
}


def patch_dex(data):
    _check_source(data, DEX, 'hnTelephony classes.dex')
    result = bytearray(data)
    # isCDMAValid 的单模 CDMA 分支仍直接返回真。复用其日志区，不变更方法长度。
    # 仅从 0064 的卡型提示分支进入。双模式、显式 CDMA 有效和无提示分支不经过此处。
    result[0x4ef02:0x4ef40] = bytes.fromhex(
        '0f01 '                  # 0005 单模直接返回真
        '5540 d502 3800 1c00 '   # 0006 没有 GSM 实例则保留原选择
        '5440 ce02 3900 1800 '   # 000a 已有 CDMA IMSI
        '5440 cf02 3900 1400 '   # 000e 已有 CDMA MCCMNC
        '5240 d902 1303 7a00 3330 0e00 '  # 0012 原始标志必须为 ICCID、SPN、GID1/2、SPECIAL
        '5440 d002 3800 0a00 '   # 0018 GSM IMSI 为 null
        '5440 d102 3800 0600 '   # 001c GSM MCCMNC 为 null
        '5440 d602 3900 4800')   # 0020 ICCID 非 null 才转至 006a，原服务仍检查空串
    result[0x4efc0:0x4efc2] = bytes.fromhex('28a2')  # 0064 -> 0006
    result[12:32] = sha1(result[32:]).digest()
    pack_into('<I', result, 8, adler32(result[12:]))
    _check_source(result, NEW_DEX, '候选 hnTelephony classes.dex')
    return bytes(result)


def patch_jar(data):
    _check_source(data, TARGETS[EXT], EXT)
    result = replace_stored_dex(data, 'classes.dex', patch_dex)
    _check_source(result, PINS[EXT], EXT)
    return result


def patch_tree(data):
    _check_source(data, TARGETS[TREE], TREE)
    jar = read(IMAGE, EXT)
    if metadata(jar) != data:
        raise ValueError('r50 电话扩展框架与原始树不匹配')
    result = metadata(patch_jar(jar))
    _check_source(result, PINS[TREE], TREE)
    return result


def system_plan(release=RELEASE):
    if release != RELEASE:
        raise ValueError(f'未知 r51 候选 {release}')
    return {EXT: patch_jar, TREE: patch_tree}, PINS.copy()


def stage_system(source, destination):
    if source.resolve() == destination.resolve():
        raise ValueError('不得覆写 r50 基线')
    replace_tar_entries(source, destination, system_plan()[0])


def check_payloads(image):
    jar = read(image, EXT)
    tree = read(image, TREE)
    _check_source(jar, PINS[EXT], EXT)
    _check_source(tree, PINS[TREE], TREE)
    if metadata(jar) != tree:
        raise ValueError('r51 电话扩展框架与校验树不匹配')
