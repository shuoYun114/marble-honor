"""独立候选，避免同一 EF_ICCID 读取无限调用自身。"""
from hashlib import sha1
from struct import pack_into
import subprocess
from zlib import adler32

from prepare_dsu_r18 import WORK
from r46_jar import replace_stored_dex
from r47_sim import SIM, TARGETS, META, metadata
from stage_r45_system import _check_source

DEX = '86b4a84f16340164d2b5e746e3482e75456bb0acf2afca172a49b0feac762de3'
TARGET = 'fe5515f5142910bf5c975a752c93553c0178ffe8d12aa251e9068911d8819a5f'
TREE = '9c0ff3cc0c8350c354e0943c1923b8e569f9d51982b793f52a482ba37c6fca48'
PINS = {SIM: TARGET, SIM + META: TREE}

# 事件 4 的原有两个 try 区间为 [1676,169a) 和 [169e,16ed)。
# 保留所有 catch 入口，异常和成功都交回原厂通知、加载计数路径。
BLOCKS = {
    0x30cde0: bytes.fromhex(
        '1310 0100 '                      # 1676 两段异常处理都须按已加载记录结算
        '5204 d604 5400 d804 1f00 5802 '  # 1678 v4=msg.arg1，v0=AsyncResult
        '5403 c704 3803 3700 '            # 167e 无异常才到 16b7 解码
        '3904 3200 2034 3005 3804 2e00 '  # 1682 已重试或非 CommandException 到 16b4
        '1f03 3005 6e10 8616 0300 0c02 '  # 1688 getCommandError()
        '6203 1b09 3332 2400 '            # 168e 只有 REQUEST_NOT_SUPPORTED 重试
        '5410 6838 1242 1213 1204 '       # 1692 mFh，what=4，arg1=1，arg2=0
        '6e40 5306 2143 0c02 0000 '       # 1697 obtainMessage(4,1,0)
        '1303 e22f '                      # 169c EF_ICCID
        '6e30 5d85 3002 281b'),           # 169e 加载成功提交后跳 16bc
    0x30ce5c: bytes.fromhex(
        '1310 0100 285b '                 # 16b4 经 1711 通知原始异常
        '5402 c804 1f02 2a15 2808 '       # 16b7 成功路径回 16c3
        '5210 8e38 d800 0001 5910 8e38 '  # 16bc 原加载计数加一
        '285a'),                          # 16c2 经 171c 进入 174a onRecordLoaded
}


def _patch_dex(data):
    _check_source(data, DEX, 'SIMRecords classes.dex')
    result = bytearray(data)
    for start, block in BLOCKS.items():
        result[start:start + len(block)] = block
    result[12:32] = sha1(result[32:]).digest()
    pack_into('<I', result, 8, adler32(result[12:]))
    return bytes(result)


def patch(content):
    _check_source(content, TARGETS[SIM], SIM)
    result = replace_stored_dex(content, 'classes.dex', _patch_dex)
    _check_source(result, TARGET, SIM)
    return result


def patch_meta(content):
    _check_source(content, TARGETS[SIM + META], SIM + META)
    source = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + SIM,
                                      WORK / 'r48-blur-trial/system.img'])
    if metadata(source) != content:
        raise ValueError('r48 电话框架与校验树不匹配')
    result = metadata(patch(source))
    _check_source(result, TREE, SIM + META)
    return result
