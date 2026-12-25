"""修复锁屏液态大时钟跨窗口硬件缓冲提交与前景回退，并核验完整绘制链路。"""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from struct import pack, unpack_from
from zipfile import ZipFile

from build_r46_overlays import PINS, SYSTEMUI
import marble_face_r61 as face
import marble_hwui_r61 as hwui
from stage_r45_system import _check_source

PATH = hwui.PATH
SOURCE = hwui.TARGET
TARGET = '1bbe0eaa4e551ff291ecb326d6684056401ef447197b05db79db8ca6b020b927'

SP = hwui.SP
ZR = hwui.ZR
NE = 1
NOP = 0xd503201f

# AHardwareBuffer_Desc::format 偏移（desc 位于 [sp + 0x38]，字段顺序 width/height/layers/format）
AHB_DESC_FORMAT_OFFSET = 0x44
# 前景文本玻璃着色器全局指针槽位（0x1003040 = gForegroundTextGlassEffect）
FG_TEXT_SHADER_PAGE = 0x1003000
FG_TEXT_SHADER_OFFSET = 0x40


def store32(src: int, base: int, offset: int) -> int:
    if offset < 0 or offset % 4 != 0 or offset // 4 >= (1 << 12):
        raise ValueError(f'32 位存储偏移无效：{offset:#x}')
    return 0xb9000000 | ((offset // 4) << 10) | (base << 5) | src


def adrp(dest: int, pc: int, target_page: int) -> int:
    if target_page & 0xfff:
        raise ValueError(f'ADRP 目标未按 4KB 对齐：{target_page:#x}')
    delta = (target_page >> 12) - (pc >> 12)
    if not -(1 << 20) <= delta < (1 << 20):
        raise ValueError(f'ADRP 页偏移超出范围：{pc:#x} → {target_page:#x}')
    imm = delta & 0x1fffff
    return 0x90000000 | ((imm & 3) << 29) | ((imm >> 2) << 5) | dest


def move32(dest: int, src: int) -> int:
    return 0x2a0003e0 | (src << 16) | dest


# 1. 跨窗口锁屏液态大时钟根因修复（0xa9a0c0..0xa9a0d4）：
#    r61 跳过 AHardwareBuffer_allocate 改用进程内 RenderTarget，导致 entry->ahb 恒为空，
#    0x49cd1c 的 GraphicBuffer::fromAHardwareBuffer(entry->ahb) 返回空并被 0x49cf50 跳过提交，
#    SurfaceFlinger 收不到文字 SDF 层而锁屏大时钟彻底空白。
#    改为保留缓存键 w25=0x38，仅将 AHardwareBuffer_Desc.format([sp+0x44]) 改写为
#    AHARDWAREBUFFER_FORMAT_R8G8B8A8_UNORM(1)，正常分配跨进程 AHB 并经 WrapAndroidHardwareBuffer
#    绑定渲染，保证 SurfaceFlinger 收到有效 GraphicBuffer 且 .a 通道 SDF 遮罩语义不变。
# 2. 静态壁纸前景安全回退（0x45745c → 0xa9a0d8..0xa9a0f4）：
#    若 getBlurCache 返回空(x19==0) 或前景文本着色器指针([0x1003040])为空，清零 w23，
#    使外层 0x4475ac 回退绘制普通时钟文字而不吞字；x19 非空时仍跳回 0x457460 执行 incRef，
#    严格匹配 0x457524 的 decRef([sp+0x210])，防止引用计数失衡。
AHB_FORMAT_MAP = {
    0xa9a0c4: hwui.conditional_branch(0xa9a0c4, 0xa9a0d0, NE),
    0xa9a0c8: hwui.move_imm32(8, 1),
    0xa9a0cc: store32(8, SP, AHB_DESC_FORMAT_OFFSET),
    0xa9a0d0: hwui.branch(0xa9a0d0, 0xd4ad10, link=True),
    0xa9a0d4: hwui.branch(0xa9a0d4, 0xa9a0b8),
}

FOREGROUND_FALLBACK = {
    0x45745c: hwui.branch(0x45745c, 0xa9a0d8),
    0xa9a0d8: hwui.compare_branch(0xa9a0d8, 0xa9a0f0, 19),
    0xa9a0dc: adrp(8, 0xa9a0dc, FG_TEXT_SHADER_PAGE),
    0xa9a0e0: hwui.load64(8, 8, FG_TEXT_SHADER_OFFSET),
    0xa9a0e4: hwui.compare_branch(0xa9a0e4, 0xa9a0ec, 8, nonzero=True),
    0xa9a0e8: move32(23, ZR),
    0xa9a0ec: hwui.branch(0xa9a0ec, 0x457460),
    0xa9a0f0: move32(23, ZR),
    0xa9a0f4: hwui.branch(0xa9a0f4, 0x45746c),
    0xa9a0f8: NOP,
}

REPLACEMENTS = AHB_FORMAT_MAP | FOREGROUND_FALLBACK

# 锁定 r61 libhwui.so 对应偏移的原指令字。
ORIGINAL = {
    0x45745c: 0xb4000093,
    0xa9a0c4: 0x54000060,
    0xa9a0c8: 0x940ac312,
    0xa9a0cc: 0x17fffffb,
    0xa9a0d0: 0x294707e0,
    0xa9a0d4: 0x9101e3e8,
    0xa9a0d8: 0x940abe36,
    0xa9a0dc: 0x910043e8,
    0xa9a0e0: 0x9101e3e2,
    0xa9a0e4: 0xaa1603e0,
    0xa9a0e8: 0x52800021,
    0xa9a0ec: 0x52800023,
    0xa9a0f0: 0xaa1f03e4,
    0xa9a0f4: 0x97fdab53,
    0xa9a0f8: 0x14000053,
}


def patch(data: bytes) -> bytes:
    for address, expected in ORIGINAL.items():
        if address + 4 > len(data) or unpack_from('<I', data, address)[0] != expected:
            raise ValueError(f'{PATH} 在 {address:#x} 的 r61 原指令不匹配')
    if sha256(data).hexdigest() != SOURCE:
        raise ValueError(f'{PATH} 的 r61 源文件摘要不匹配')
    result = bytearray(data)
    for address, instruction in REPLACEMENTS.items():
        result[address:address + 4] = pack('<I', instruction)
    if sha256(result).hexdigest() != TARGET:
        raise ValueError(f'{PATH} 的 r62 目标文件摘要不匹配')
    return bytes(result)


def apply(tree: Path) -> None:
    library = tree / PATH
    library.write_bytes(patch(library.read_bytes()))


def verify(ui, magic, library):
    _check_source(ui, PINS[SYSTEMUI], SYSTEMUI)
    _check_source(magic, face.TARGET, face.JAR)
    with ZipFile(BytesIO(ui)) as apk, ZipFile(BytesIO(magic)) as jar:
        config = json.loads(apk.read('assets/business_config.json'))
        if len(config) != 8 or any(group[key]['shape'] != 'Text' for group in config.values()
                                  for key in ('long_clock_config', 'short_clock_config')):
            raise ValueError('长短时钟的文字形状不符')
        # 读取调用指令的真实方法索引，再由方法表查名称。
        for dex, calls in (
            (apk.read('classes2.dex'), {0x71fc9c: 'isLongClock', 0x73a2f6: 'getFontColor',
                                        0x73a31c: 'setTextColor', 0x73a338: 'getGradientColor'}),
            (apk.read('classes4.dex'), {0x257bbc: 'isLiquidBlurType', 0x257be4: 'getRefractor',
                                        0x257bf8: 'getDepth', 0x257c0c: 'getThickness', 0x257c20: 'getDispersion',
                                        0x257d7a: 'getShape', 0x258170: 'applyBlur', 0x2588f6: 'createMaterial',
                                        0x258962: 'setGlassParamEx', 0x258a56: 'getErode', 0x258a5e: 'setSigma',
                                        0x258ae4: 'setBlurParamEx', 0x258b22: 'setEdgeLightParamEx',
                                        0x258b9a: 'setLayer', 0x258be8: 'setBitmap',
                                        0x258c84: 'setHnMaterial', 0x258d84: 'setShapeParamEx'}),
            (jar.read('classes.dex'), {0x2f781c: 'ordinal', 0x2f7824: 'setType', 0x2f5c44: 'setHnMaterial'}),
        ):
            strings = unpack_from('<I', dex, 60)[0]
            methods = unpack_from('<I', dex, 92)[0]
            for pc, name in calls.items():
                index = unpack_from('<H', dex, pc + 2)[0]
                string_id = unpack_from('<I', dex, methods + 8 * index + 4)[0]
                pos = unpack_from('<I', dex, strings + 4 * string_id)[0]
                if dex[pc] not in (0x6e, 0x71, 0x72) or not dex.startswith(bytes([len(name)]) + name.encode() + b'\0', pos):
                    raise ValueError(f'时钟调用不符 {pc:#x} {name}')
        if dex[0x2f7560:0x2f7566] != bytes.fromhex('1a01 f194 1262'):
            raise ValueError('文字枚举的序号不是 6')

    for pc, target in (
        (0x456d9c, 0x459c30), (0x456e50, 0x6df2c0), (0x448ffc, 0x6df2c0),
        (0x6df3b4, 0xb5c698), (0x6df420, 0x5ac020), (0x6df4c4, 0x45e504),
        (0x49cd1c, 0xd4a270), (0xaa42f8, 0xa843c4), (0xa9a0d0, 0xd4ad10),
        (0x456aa8, 0x603c78), (0x456be0, 0x603c78), (0x456fd8, 0xa9342c),
        (0x4573d8, 0xa054b0), (0x4574cc, 0x9f062c), (0x9f085c, 0x4d1c2c),
        (0x9f0c64, 0xb205f0), (0x9f0c80, 0x4c3680), (0x9f0cc8, 0x4456b0),
        (0x9f41ac, 0xa00130), (0x9f426c, 0x9ef114),
    ):
        if unpack_from('<I', library, pc)[0] != hwui.branch(pc, target, link=True):
            raise ValueError(f'图形调用不符 {pc:#x} → {target:#x}')

    for pc, expected in (
        (0x49cf50, hwui.compare_branch(0x49cf50, 0x49d134, 23)),
        (0xa9a0c0, hwui.compare_imm32(25, 0x38)),
        *REPLACEMENTS.items(),
    ):
        if unpack_from('<I', library, pc)[0] != expected:
            raise ValueError(f'时钟补丁指令不符 {pc:#x}')

    if b'-pow(sdfImage.eval(p).a, 0.8)' not in library[0x4d69c:0x4e7b4]:
        raise ValueError('前景文字掩码通道变化')
    _check_source(library, TARGET, PATH)
