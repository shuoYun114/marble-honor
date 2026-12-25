"""修复锁屏文本玻璃的表面分配和失败路径。"""
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack_from

PATH = 'system/lib64/libhwui.so'
SOURCE = '5ed49fe91255d2c25b0c6efea9fed59d5dfd6fa441ea13aa0d2f8fe3d8f6b5af'
TARGET = '08994db628e23aa72c01cd9956d74a0ede6a623311bfd62b7514b8139bad093b'


def relative(pc: int, target: int, bits: int) -> int:
    distance, remainder = divmod(target - pc, 4)
    if remainder or not -(1 << (bits - 1)) <= distance < (1 << (bits - 1)):
        raise ValueError(f'AArch64 跳转距离无效：{pc:#x} → {target:#x}')
    return distance & ((1 << bits) - 1)


def branch(pc: int, target: int, *, link: bool = False) -> int:
    return (0x94000000 if link else 0x14000000) | relative(pc, target, 26)


def compare_branch(pc: int, target: int, register: int, *, wide=True, nonzero=False) -> int:
    return (0x34000000 | (int(wide) << 31) | (int(nonzero) << 24)
            | (relative(pc, target, 19) << 5) | register)


def conditional_branch(pc: int, target: int, condition: int) -> int:
    return 0x54000000 | (relative(pc, target, 19) << 5) | condition


def load64(dest: int, base: int, offset: int) -> int:
    return 0xf9400000 | ((offset // 8) << 10) | (base << 5) | dest


def store64(src: int, base: int, offset: int) -> int:
    return 0xf9000000 | ((offset // 8) << 10) | (base << 5) | src


def pair_load32(first: int, second: int, base: int, offset: int) -> int:
    return 0x29400000 | ((offset // 4) << 15) | (second << 10) | (base << 5) | first


def multiply_wide(dest: int, first: int, second: int) -> int:
    return 0x9ba07c00 | (second << 16) | (first << 5) | dest


def add64(dest: int, base: int, value: int) -> int:
    return 0x91000000 | (value << 10) | (base << 5) | dest


def compare_imm32(register: int, value: int) -> int:
    return 0x7100001f | (value << 10) | (register << 5)


def move64(dest: int, src: int) -> int:
    return 0xaa0003e0 | (src << 16) | dest


def move_imm32(dest: int, value: int) -> int:
    return 0x52800000 | (value << 5) | dest


SP = 31
ZR = 31
EQ = 0
LT = 0xb

# 改用原标量循环搬移缓存引用。循环仍逐项搬移并清空旧指针，
# 释放的指令空间用于分配失败分支。小缓存使用的本来就是这个循环。
GUARDS = {
    0xa844e0: branch(0xa844e0, 0xa845dc),
    0xa845d8: branch(0xa845d8, 0xa84670),
    # 首次分配后仍未插入缓存。出参接收空，走原栈保护检查和尾声。
    0xa845dc: load64(26, SP, 88),
    0xa845e0: compare_branch(0xa845e0, 0xa845ec, 26),
    0xa845e4: load64(19, 27, 3128),
    0xa845e8: branch(0xa845e8, 0xa844e4),
    0xa845ec: store64(ZR, 25, 0),
    0xa845f0: branch(0xa845f0, 0xa84940),
    # 替换分配失败时保留原缓存项，由原收尾释放查找时持有的 x26。
    0xa845f4: load64(23, SP, 88),
    0xa845f8: compare_branch(0xa845f8, 0xa84604, 23, nonzero=True),
    0xa845fc: move64(19, ZR),
    0xa84600: branch(0xa84600, 0xa84914),
    0xa84604: load64(8, 27, 3128),
    0xa84608: branch(0xa84608, 0xa84844),
    0xa8475c: compare_branch(0xa8475c, 0xa845ec, 26),
    # 两个原有表面空值分支也要避开紧随其后的尺寸读取。
    0xa84774: compare_branch(0xa84774, 0xa845fc, 20),
    0xa847a0: compare_branch(0xa847a0, 0xa845fc, 20),
    0xa84840: branch(0xa84840, 0xa845f4),
}
# 文字原图（扩展字段 +0x78）、四边各加 4 像素的滤镜目标（+0x70）和缓存
# 必须一起换。原库的 MakeN32Premul(int, int) 返回 RGBA8888，颜色空间为空。
# 保留 0x38 作为文本缓存键，不把它当作物理格式交给硬件缓冲分配器。
N32 = 0xd499b0
TEXT_SURFACE = {
    0x456a80: branch(0x456a80, N32, link=True),
    0x456bb8: branch(0x456bb8, N32, link=True),
    0xa9a084: conditional_branch(0xa9a084, 0xa9a0fc, LT),
    0xa9a08c: conditional_branch(0xa9a08c, 0xa9a0fc, LT),
    0xa9a090: compare_branch(0xa9a090, 0xa9a0fc, 22),
    0xa9a0b4: branch(0xa9a0b4, 0xa9a0c0),
    0xa9a0bc: branch(0xa9a0bc, 0xa9a0fc),
    0xa9a0c0: compare_imm32(25, 0x38),
    0xa9a0c4: conditional_branch(0xa9a0c4, 0xa9a0d0, EQ),
    0xa9a0c8: branch(0xa9a0c8, 0xd4ad10, link=True),
    0xa9a0cc: branch(0xa9a0cc, 0xa9a0b8),
    0xa9a0d0: pair_load32(0, 1, SP, 56),
    0xa9a0d4: add64(8, SP, 120),
    0xa9a0d8: branch(0xa9a0d8, N32, link=True),
    0xa9a0dc: add64(8, SP, 16),
    0xa9a0e0: add64(2, SP, 120),
    0xa9a0e4: move64(0, 22),
    0xa9a0e8: move_imm32(1, 1),
    0xa9a0ec: move_imm32(3, 1),
    0xa9a0f0: move64(4, ZR),
    0xa9a0f4: branch(0xa9a0f4, 0xa04e40, link=True),
    0xa9a0f8: branch(0xa9a0f8, 0xa9a244),
    # 有外部缓冲仍按原描述符的行距计费。内部纹理由 Skia 管理行距，
    # 缓存记录逻辑字节数，先做 64 位乘法再左移两位。
    0xa9a3d8: branch(0xa9a3d8, 0xa9a404),
    0xa9a404: move64(0, 26),
    0xa9a408: compare_branch(0xa9a408, 0xa9a3dc, 26, nonzero=True),
    0xa9a40c: pair_load32(8, 9, 21, 12),
    0xa9a410: multiply_wide(8, 8, 9),
    0xa9a414: 0xd37ef508,  # lsl x8, x8, #2
    0xa9a418: branch(0xa9a418, 0xa9a458),
}

# 外部导入失败时释放分配器给 Make 的那份引用。内部表面走同一清理块，
# 此时栈上的 AHB 为空。进入此块时 [sp+16] 已经判定为空。
RELEASE = {
    0xa9a3f4: load64(0, SP, 96),
    0xa9a3f8: compare_branch(0xa9a3f8, 0xa9a0fc, 0),
    0xa9a3fc: branch(0xa9a3fc, 0xd49c20, link=True),
    0xa9a400: branch(0xa9a400, 0xa9a0fc),
}

# 空出参清除原节点对旧表面的引用，随后走普通图层分配。
# 只有分配出有效表面时才通知绘制侧该掩码需要重绘。
LAYER = {
    0xaa438c: branch(0xaa438c, 0xa8460c),
    0xa8460c: load64(9, SP, 8),
    0xa84610: compare_branch(0xa84610, 0xa8461c, 9),
    0xa84614: move_imm32(9, 1),
    0xa84618: branch(0xa84618, 0xaa4390),
    0xa8461c: branch(0xa8461c, 0xaa4390),
}

REPLACEMENTS = GUARDS | TEXT_SURFACE | RELEASE | LAYER

# 锁定原 ELF 的逐条指令字。虚拟地址等于文件偏移。
ORIGINAL = {
    0x456a80: 0x9423cc1c,
    0x456bb8: 0x9423cbce,
    0xa844e0: 0xf9461f73,
    0xa845d8: 0xf102615f,
    0xa845dc: 0x540004a3,
    0xa845e0: 0x927df148,
    0xa845e4: 0x8b080349,
    0xa845e8: 0x91002129,
    0xa845ec: 0xeb09029f,
    0xa845f0: 0x54000142,
    0xa845f4: 0x8b190ea9,
    0xa845f8: 0x8b170108,
    0xa845fc: 0xcb090108,
    0xa84600: 0xaa1403e9,
    0xa84604: 0x8b1b0108,
    0xa84608: 0x91002108,
    0xa8460c: 0xeb08035f,
    0xa84610: 0xaa1a03e8,
    0xa84614: 0x540002e3,
    0xa84618: 0xd343fd48,
    0xa8461c: 0x6f00e400,
    0xa8475c: 0xb400009a,
    0xa84774: 0xb4000094,
    0xa847a0: 0xb4000094,
    0xa84840: 0xf9461f68,
    0xa9a084: 0x540002ab,
    0xa9a08c: 0x5400026b,
    0xa9a090: 0xb4000256,
    0xa9a0b4: 0x940ac317,
    0xa9a0bc: 0xb0ffaf61,
    0xa9a0c0: 0x91226821,
    0xa9a0c4: 0xf0ffb1c2,
    0xa9a0c8: 0x91141c42,
    0xa9a0cc: 0x528000c0,
    0xa9a0d0: 0x940ab964,
    0xa9a0d4: 0x1400000a,
    0xa9a0d8: 0xb0ffaf61,
    0xa9a0dc: 0x91226821,
    0xa9a0e0: 0xf0ffb242,
    0xa9a0e4: 0x91149842,
    0xa9a0e8: 0x528000c0,
    0xa9a0ec: 0x2a1803e3,
    0xa9a0f0: 0x2a1703e4,
    0xa9a0f4: 0xaa1603e5,
    0xa9a0f8: 0x940ab95a,
    0xa9a3d8: 0xaa1a03e0,
    0xa9a3f4: 0xb0ffaf61,
    0xa9a3f8: 0x91226821,
    0xa9a3fc: 0xf0ffaf82,
    0xa9a400: 0x912a4042,
    0xa9a404: 0x528000c0,
    0xa9a408: 0x940ab896,
    0xa9a40c: 0xaa1f03f5,
    0xa9a410: 0xf9400bf6,
    0xa9a414: 0xb50002f6,
    0xa9a418: 0x17ffff3a,
    0xaa438c: 0x52800029,
}


def patch(data: bytes) -> bytes:
    for address, expected in ORIGINAL.items():
        if address + 4 > len(data) or unpack_from('<I', data, address)[0] != expected:
            raise ValueError(f'{PATH} 在 {address:#x} 的原指令不匹配')
    if sha256(data).hexdigest() != SOURCE:
        raise ValueError(f'{PATH} 的源文件摘要不匹配')
    result = bytearray(data)
    for address, instruction in REPLACEMENTS.items():
        result[address:address + 4] = pack('<I', instruction)
    if sha256(result).hexdigest() != TARGET:
        raise ValueError(f'{PATH} 的目标文件摘要不匹配')
    return bytes(result)


def apply(tree: Path) -> None:
    library = tree / PATH
    library.write_bytes(patch(library.read_bytes()))
