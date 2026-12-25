"""r53 离线候选。保留已提交的特殊文件请求，只在等待期间接收回调。"""
from hashlib import sha1
from struct import pack_into
from zlib import adler32

import stage_r51_system as base
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source

PATH, TREE = base.EXT, base.TREE
SOURCE = base.PINS[PATH]
TARGET = '4f0d5fb7a44809e6e84eab10d3298097abf4263e3e07421019ffc6f864c4d384'
TREE_TARGET = '4c65408db106a532752dd128a2a48bdd86d1c536587bdb389696c68e38319f3b'
DEX_TARGET = 'd0681862b9811ccbd3c63ec7eb632ad51c9324e06271ed6a758f602f3fefe4af'
EDITS = (
    # requestSpecialFile 0057 失败日志之后继续下一项，沿用原循环尾和最终计数判定。
    (0x4de16, '6203 bf02 4b01 0308 0f01', '2805 0000 0000 0000 0000'),
    # addSpecialFileResult 0010 仅允许状态 1，忽略已重置到 0 或已结束的 2。
    (0x4e1e8, '1221 3301 0800', '1211 3201 0800'),
)


def patch_dex(data):
    _check_source(data, base.NEW_DEX, 'r53 电话扩展 DEX')
    result = bytearray(data)
    for pos, old, new in EDITS:
        src, dst = bytes.fromhex(old), bytes.fromhex(new)
        if len(src) != len(dst) or result[pos:pos+len(src)] != src:
            raise ValueError(f'特殊文件处理指令不匹配 {pos:#x}')
        result[pos:pos+len(src)] = dst
    result[12:32] = sha1(result[32:]).digest()
    pack_into('<I', result, 8, adler32(result[12:]))
    result = bytes(result)
    _check_source(result, DEX_TARGET, '特殊文件处理 DEX')
    return result


def patch(data):
    _check_source(data, SOURCE, PATH)
    jar = replace_stored_dex(data, 'classes.dex', patch_dex)
    _check_source(jar, TARGET, PATH)
    return jar


def patch_tree(data, jar):
    _check_source(data, base.PINS[TREE], TREE)
    if metadata(jar) != data:
        raise ValueError('r53 电话扩展框架与校验树不一致')
    result = metadata(patch(jar))
    _check_source(result, TREE_TARGET, TREE)
    return result
