"""marble 的 SIM/USIM 卡标识走标准 EF_ICCID，保留荣耀接收和策略流程。"""
from functools import lru_cache, partial
from hashlib import sha1, sha256
from struct import pack, pack_into
import subprocess
from zlib import adler32

from prepare_dsu_r18 import WORK
from r46_jar import replace_stored_dex
from stage_r45_system import _check_source

SIM = 'system/framework/telephony-common.jar'
EXT = 'system/framework/hnTelephony-common.jar'
SOURCES = {
    SIM: '91925731110846a4868bf18ae39c460cc121350e1b6d6da1e0e49579cd556b51',
    EXT: '25b9b3a433647965b309c483d07d2cbbc567309ae0988860316969f33278c3e4',
}

META = '.fsv_meta'
SOURCES.update({
    SIM + META: '63849d61fdeccfc9935306ad5dc73553756bd760da07f52c77e13952bf9caf20',
    EXT + META: '9584d3b70c1222b70587e3f702852b73521003c51fb0e16fc727b1bc0fc145ae',
})
TARGETS = {
    SIM: '08becaa6ed5e172568b92b59c9852e13ea7595ab2bf7e56b774c829fead8c583',
    SIM + META: '028a18d71fe45e69c5a523ced71aabb490d55b40376761cf10557a779a90d972',
    EXT: '4bccd66c46ad35d2b97f275d18f9875bf37d85d892750454096914e7bd5f44b8',
    EXT + META: '699385567f0f79132b5ff5b273d91d587b1b20517950ab00ed1fe4680257c5a8',
}


def _dex(path, data):
    dex = bytearray(data)
    if path == SIM:
        # fetchSimRecords 和 onLocked：跳到各自现成的 EF_ICCID 分支。
        for offset, reg in ((0x309704, 1), (0x30dbb8, 0)):
            if dex[offset:offset + 4] != bytes((0x38, reg, 12, 0)):
                raise ValueError('SIMRecords 分支变化')
            dex[offset:offset + 4] = bytes.fromhex('2900 0c00')
    elif path == EXT:
        # HwSIMRecords 构造时父类已设置 mFh。保留事件 4 和原加载计数。
        dex[0xf5c6c:0xf5c8a] = bytes.fromhex(
            '1240 6e20 ed19 0300 0c02 '  # v2 = obtainMessage(EVENT_GET_ICCID_DONE)
            '5431 b510 1300 e22f '       # v1 = mFh, v0 = EF_ICCID
            '6e30 1d20 0102 '            # v1.loadEFTransparent(v0, v2)
            '0000 0000 0000')
    else:
        raise ValueError(path)
    dex[12:32] = sha1(dex[32:]).digest()
    pack_into('<I', dex, 8, adler32(dex[12:]))
    return bytes(dex)


def patch_jar(path, content):
    _check_source(content, SOURCES[path], path)
    result = replace_stored_dex(content, 'classes.dex', lambda data: _dex(path, data))
    _check_source(result, TARGETS[path], path)
    return result


def metadata(data):
    """仅适用当前两份无盐、无签名、4 KiB SHA-256 树的原始布局。"""
    block = 4096
    header = pack('<IBBBBIQ', 1, 1, 1, 12, 0, 0, len(data))
    tree = b''
    while len(data) > block:
        level = b''.join(sha256(data[i:i + block].ljust(block, b'\0')).digest()
                         for i in range(0, len(data), block))
        data = level + bytes(-len(level) % block)
        tree = data + tree
    root = sha256(data.ljust(block, b'\0')).digest()
    return (header + root).ljust(block, b'\0') + tree


@lru_cache(maxsize=2)
def patch_meta(path, content):
    _check_source(content, SOURCES[path], path)
    jar = path.removesuffix(META)
    data = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + jar,
                                    WORK / 'r46-compat-trial/system.img'])
    patched = patch_jar(jar, data)
    if metadata(data) != content:
        raise ValueError(f'无法复现原始校验树：{path}')
    result = metadata(patched)
    _check_source(result, TARGETS[path], path)
    return result


TRANSFORMS = {path: partial(patch_meta if path.endswith(META) else patch_jar, path)
              for path in SOURCES}
