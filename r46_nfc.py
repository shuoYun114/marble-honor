"""r46：修复 system 中覆盖 NFC 开关的默认属性及荣耀私有扩展启动等待。"""

from hashlib import sha256

DEFAULT_PROP = 'product_h/def/default/prop/local.prop'
NFC_JNI = 'system/lib64/libnfc_nci_jni.so'


def _replace_at(path: str, data: bytes, offset: int, old: bytes, new: bytes) -> bytes:
    source, target, _ = PATCHES[path]
    if sha256(data).hexdigest() != source:
        raise ValueError(f'{path} r45 源文件 SHA-256 不匹配')
    if offset < 0 or not data.startswith(old, offset):
        raise ValueError(f'{path} 未找到预期补丁位置')
    result = data[:offset] + new + data[offset + len(old):]
    if sha256(result).hexdigest() != target:
        raise ValueError(f'{path} r46 目标 SHA-256 不匹配')
    return result


def patch_default_prop(data: bytes) -> bytes:
    old = b'msc.config.nfc_on=false\n'
    return _replace_at(DEFAULT_PROP, data, data.find(old), old, b'msc.config.nfc_on=true\n')


def patch_nfc_jni(data: bytes) -> bytes:
    # marble 仅有标准 NFC HAL。initHnHal 中私有 HIDL 为空时，CBZ X8 直接走原函数尾声，
    # 不进入 IHnNfc 的无限等待（改为非阻塞查询仍会触发其非空断言）。
    return _replace_at(NFC_JNI, data, 0x2631A0,
                       bytes.fromhex('08 04 00 b4'),  # cbz x8, 0x263220
                       bytes.fromhex('28 0a 00 b4'))  # cbz x8, 0x2632e4


PATCHES = {
    DEFAULT_PROP: (
        '9e31bc45110df033ad34e48cf94b9e94e7d470b7669a20506e857496f9a3127e',
        'e643581a5084278c68dcdf48c04bbe91838efc02de89d946052b7bbdab32e670',
        patch_default_prop,
    ),
    NFC_JNI: (
        '4c5d785d60688804df97da06cc5de0830effead81e9507dfb580471d5d0a911a',
        '6f091264df010b6f33a29afe38623a71c72be886d868c20f69599d98a1e04480',
        patch_nfc_jni,
    ),
}
