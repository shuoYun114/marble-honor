"""r46：修正 marble 自动亮度写库时的精度，保留面板映射和 HBM。"""

from hashlib import sha1, sha256
from io import BytesIO
from struct import pack_into
from zipfile import ZipFile
from zlib import adler32, crc32


PATH = 'system/framework/services-magic.jar'
SOURCE_SHA256 = 'f8b3da12dd3dc0d71454021b4fe08355c8a7c06e3b7f58db487221d0d6d00876'
TARGET_SHA256 = '76827239a5f06fb721f93960fbc52a8c4faade1a4350c44caac6914198b0a401'

# classes.dex: HwLightsService$HnBrightnessHandler.handleMessage，what == 0。
_AUTO_DB = bytes.fromhex(
    '5504 e33d 1505 8040 '       # 读取 mIsHighPrecision 和暗光常量 4.0f
    '3804 5900 '                 # if-eqz v4, +0x59，跳过万级换算
    '7120 7261 b000 0a0b '       # brightnessFloat10000ToFloat
    '7110 2212 0b00 0a00'        # brightnessFloatToFloat255
)


def _patch_auto_db(dex: bytearray) -> None:
    if dex.count(_AUTO_DB) != 1:
        raise ValueError('自动亮度写库分支不唯一或已漂移')
    branch = dex.index(_AUTO_DB) + 8
    # marble 使用 SurfaceControl：hnMapIntoRealBacklightLevel 和 SDR 入口都传万级值，
    # 与面板节点的精度无关。仅用两个 nop 让写库消息走原厂万级换算和暗光修正。
    dex[branch:branch + 4] = bytes(4)


def patch_brightness(content: bytes) -> bytes:
    return patch_magic_dex(content, SOURCE_SHA256, TARGET_SHA256, _patch_auto_db)


def patch_magic_dex(content, source, target, transform):
    """按发布顺序叠加 services-magic 的等长补丁，每一步都校验独立摘要。"""
    if sha256(content).hexdigest() != source:
        raise ValueError(f'{PATH} 源文件 SHA-256 不匹配')
    # 已锁定的 JAR 首项是未压缩、对齐到偏移 44 的 classes.dex。原位修改保留所有填充。
    with ZipFile(BytesIO(content)) as jar:
        dex = bytearray(jar.read('classes.dex'))
        central = jar.start_dir
    transform(dex)
    if len(dex) != int.from_bytes(dex[32:36], 'little'):
        raise ValueError('不能改变 DEX 长度')
    dex[12:32] = sha1(dex[32:]).digest()
    pack_into('<I', dex, 8, adler32(dex[12:]))
    result = bytearray(content)
    result[44:44 + len(dex)] = dex
    crc = crc32(dex)
    pack_into('<I', result, 14, crc)
    pack_into('<I', result, central + 16, crc)
    digest = sha256(result).hexdigest()
    if digest != target:
        raise ValueError(f'{PATH} 目标文件 SHA-256 不匹配: {digest}')
    return bytes(result)


PATCHES = {PATH: (SOURCE_SHA256, TARGET_SHA256, patch_brightness)}
