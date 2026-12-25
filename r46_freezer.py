"""r46: 让 marble 走原生 Binder 和 cgroup v2 冻结检测。"""

import hashlib
import io
import struct
from zipfile import ZipFile
import zlib

SOURCE = '9194634baef88a2d5bdf54e3b0fef3d42d6b9fe0c68387b938713735777857e5'
TARGET = '4f0a3735fe52324f6c763af756f173e040f4f6ff9b46e0ea7a1a2278c2457d34'

# r45 services.jar 首项为未压缩、四字节对齐的 classes.dex。
EDITS = (
    # Freezer.<clinit>：if-le 改为 if-lt。API 33 仍须通过 nativeIsFreezerSupported。
    (0x3de694, '3720 0300', '3420 0300'),
    # CachedAppOptimizer.<clinit>：未配置 msc.ams.enable_hn_frozen_app_service 时
    # 不调度 PowerKit/PGED 冻结监听和重连。保留构造器中创建的 HnFreezerController。
    (0x3cfa3a, '7120 c142 3000', '7120 c142 1000'),
    # lambda$updateUseFreezer$2：去掉无条件 mPGProxyBinderEnable=true，保留显式回调。
    # 否则 FreezeHandler 会在任务冻结前立即解冻 Binder，错误地等待 PG 代理接管。
    (0x3d0ff8, '5c23 0d5e', '0000 0000'),
)


def patch_freezer(data):
    if hashlib.sha256(data).hexdigest() != SOURCE:
        raise ValueError('r45 services.jar 源文件 SHA-256 不符')
    with ZipFile(io.BytesIO(data)) as jar:
        entry = jar.getinfo('classes.dex')
        central = jar.start_dir
    result = bytearray(data)
    name_len, extra_len = struct.unpack_from('<HH', data, 26)
    start = 30 + name_len + extra_len
    dex = memoryview(result)[start:start + entry.file_size]
    for offset, old, new in EDITS:
        slot = dex[offset:offset + len(bytes.fromhex(old))]
        if slot != bytes.fromhex(old):
            raise ValueError(f'classes.dex 指令不符：{offset:#x}')
        slot[:] = bytes.fromhex(new)

    dex[12:32] = hashlib.sha1(dex[32:]).digest()
    struct.pack_into('<I', dex, 8, zlib.adler32(dex[12:]))
    crc = zlib.crc32(dex)
    struct.pack_into('<I', result, 14, crc)
    struct.pack_into('<I', result, central + 16, crc)
    if hashlib.sha256(result).hexdigest() != TARGET:
        raise ValueError('r46 services.jar 目标 SHA-256 不符')
    return bytes(result)


PATCHES = {'system/framework/services.jar': (SOURCE, TARGET, patch_freezer)}
