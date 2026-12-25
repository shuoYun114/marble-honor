"""r63 MarbleHook 原生库、核心 DEX、内置模块、设置应用与 app_process64 注入。"""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from struct import pack_into, unpack_from

ROOT = Path(__file__).resolve().parent / 'marble-hook-r63'
APP_PROCESS64 = 'system/bin/app_process64'
APP_PROCESS64_SOURCE = 'f26e11b0f3ecc85aaa575ae73cdee652dc7f5118863d136123fd8dae6c76bc94'
# 由 r59-connect/system.img 原件确定性注入得到。
APP_PROCESS64_TARGET = 'ec6b853387f8227ed8aeb02f9723f731e4830951453cb2ddb8cb3835e7928a38'
# 注入结果保持原文件长度 51776 字节。
APP_PROCESS64_BYTES = 51776
SETTINGS_APK = 'system/priv-app/MarbleHookSettings/MarbleHookSettings.apk'
SETTINGS_PERMISSIONS = 'system/etc/permissions/privapp-permissions-marblehook.xml'
FILES = {
    'system/lib64/libmarblehook.so': (
        ROOT / 'out/libmarblehook.so',
        '14b4b11c9d0a828b968c2691b0d0eff714c84ca1b74866e6fbd772ca2f38861d'),
    'system/lib64/liblsplant.so': (
        ROOT / 'out/liblsplant.so',
        'b6833be29c3eb3bdfff3f3934057d1e6a1ea2a10e968ec8c873524259ee36a93'),
    'system/framework/marblehook/marblehook-core.dex': (
        ROOT / 'out/marblehook-core.dex',
        '4be3f8deb44c04f3066d587332ca26d40c185b6efd1118f1acf0143eddb830de'),
    'system/framework/marblehook/marblehook-builtin.apk': (
        ROOT / 'out/marblehook-builtin.apk',
        '8ee15eb23a62e5f04bc911a7aed30c3e5ea60c870474b427215ae8cc77d5582f'),
    'system/etc/marblehook/modules.d/00-marble-builtin.json': (
        ROOT / '00-marble-builtin.json',
        '020f8c55b6390dc858c7e61f54bc5124bca3c8bfd666a269c074e7ca8a0f57a5'),
    SETTINGS_APK: (
        ROOT / 'out/MarbleHookSettings.apk',
        'abcfc94f06507f9bd8d98d4a51fd3fc39efa2c026a08c8eb48110210d25900ca'),
    SETTINGS_PERMISSIONS: (
        ROOT / 'settings-app/privapp-permissions-marblehook.xml',
        '33489b9e6f2c0006b8d0dc1bee7f033e1bf685140998f5f856264847c7a38329'),
}
# 目标目录均为 system_file，无需新增域或策略。
CIL = ''

PT_LOAD = 1
PT_DYNAMIC = 2
PT_GNU_RELRO = 0x6474e552
DT_NULL = 0
DT_NEEDED = 1
DT_STRTAB = 5
DT_STRSZ = 10
DT_NAME = b'libmarblehook.so\x00'
PHDR_SIZE = 56
SHDR_SIZE = 64


def _headers(data):
    phoff, shoff = unpack_from('<QQ', data, 32)
    phentsize, phnum = unpack_from('<HH', data, 54)
    shentsize, shnum, shstrndx = unpack_from('<HHH', data, 58)
    if (phentsize, shentsize) != (PHDR_SIZE, SHDR_SIZE):
        raise ValueError('ELF 头表大小不符')
    phdrs = [list(unpack_from('<IIQQQQQQ', data, phoff + i * phentsize)) for i in range(phnum)]
    shdrs = [list(unpack_from('<IIQQQQIIQQ', data, shoff + i * shentsize)) for i in range(shnum)]
    strtab = shdrs[shstrndx]
    names = data[strtab[4]:strtab[4] + strtab[5]]
    sections = {}
    for index, header in enumerate(shdrs):
        start = header[0]
        sections[names[start:names.index(b'\0', start)].decode('ascii')] = (index, header)
    return phoff, phdrs, shoff, sections


def patch_app_process64(data: bytes) -> bytes:
    """零偏移原地 ELF64 注入，把 libmarblehook.so 插到 DT_NEEDED 末尾。"""
    if len(data) != APP_PROCESS64_BYTES:
        raise ValueError(f'app_process64 长度不符 {len(data)}')
    if sha256(data).hexdigest() != APP_PROCESS64_SOURCE:
        raise ValueError('app_process64 源文件 SHA-256 不符')
    if data[:6] != b'\x7fELF\x02\x01' or unpack_from('<H', data, 18)[0] != 183:
        raise ValueError('app_process64 不是 ELF64 LE AArch64')
    phoff, phdrs, shoff, sections = _headers(data)

    loads = [i for i, p in enumerate(phdrs) if p[0] == PT_LOAD]
    if len(loads) < 3:
        raise ValueError('LOAD 段数量不足')
    first, third = phdrs[loads[0]], phdrs[loads[2]]
    if (first[2], first[3], first[5], first[6], first[7]) != (0, 0, 0x1a4c, 0x1a4c, 0x4000):
        raise ValueError('LOAD #0 原布局不符')
    if (third[2], third[3], third[5], third[6], third[7]) != (
            0x8000, 0x8000, 0x4b8, 0x1000, 0x4000):
        raise ValueError('LOAD #2 原布局不符')
    if any(data[0x1a50:0x2010]) or any(data[0x84c0:0x8740]):
        raise ValueError('注入预留区非零')
    dynamics = [i for i, p in enumerate(phdrs) if p[0] == PT_DYNAMIC]
    relros = [i for i, p in enumerate(phdrs) if p[0] == PT_GNU_RELRO]
    if len(dynamics) != 1 or len(relros) != 1:
        raise ValueError('PT_DYNAMIC 或 PT_GNU_RELRO 数量不符')
    dynamic_ph, relro_ph = phdrs[dynamics[0]], phdrs[relros[0]]
    if (dynamic_ph[2], dynamic_ph[3], dynamic_ph[5], dynamic_ph[6]) != (0x8090, 0x8090, 0x270, 0x270):
        raise ValueError('PT_DYNAMIC 原布局不符')
    if (relro_ph[2], relro_ph[3], relro_ph[5], relro_ph[6]) != (0x8000, 0x8000, 0x4b8, 0x1000):
        raise ValueError('PT_GNU_RELRO 原布局不符')
    for name, expected in (('.dynstr', (0x8dc, 0x5a6)), ('.dynamic', (0x8090, 0x270)),
                           ('.relro_padding', (0x84b8, 0xb48))):
        if (sections[name][1][4], sections[name][1][5]) != expected:
            raise ValueError(f'{name} 原布局不符')

    image = bytearray(data)
    # 1. 原字符串表搬到 LOAD #0 尾部，追加新库名。
    dynstr = sections['.dynstr'][1]
    names = data[dynstr[4]:dynstr[4] + dynstr[5]] + DT_NAME
    if len(names) != 0x5b7:
        raise ValueError('.dynstr 新长度不符')
    image[0x1a50:0x1a50 + len(names)] = names
    pack_into('<QQ', image, phoff + loads[0] * PHDR_SIZE + 32, 0x2010, 0x2010)

    # 2. 新动态表在最后一个 DT_NEEDED 后插入自身，更新字符串表指针与大小。
    entries = [unpack_from('<QQ', data, dynamic_ph[2] + i * 16)
               for i in range(dynamic_ph[5] // 16)]
    if len(entries) != 39 or entries[-1] != (0, 0):
        raise ValueError('.dynamic 原条目数不符')
    needed = [i for i, (tag, _) in enumerate(entries) if tag == DT_NEEDED]
    if len(needed) != 14:
        raise ValueError('DT_NEEDED 数量不符')
    updated = []
    for index, (tag, value) in enumerate(entries):
        if tag == DT_NULL:
            continue
        if tag == DT_STRTAB:
            updated.append((tag, 0x1a50))
        elif tag == DT_STRSZ:
            updated.append((tag, 0x5b7))
        else:
            updated.append((tag, value))
        if index == needed[-1]:
            updated.append((DT_NEEDED, 0x5a6))
    updated.append((0, 0))
    if len(updated) != 40:
        raise ValueError('.dynamic 新条目数不符')
    for index, (tag, value) in enumerate(updated):
        pack_into('<QQ', image, 0x84c0 + index * 16, tag, value)

    # 3. 段表指向新动态表，同步扩大 LOAD #2 与 GNU_RELRO 的文件范围。
    pack_into('<QQQQQ', image, phoff + dynamics[0] * PHDR_SIZE + 8,
              0x84c0, 0x84c0, 0x84c0, 0x280, 0x280)
    for index in (loads[2], relros[0]):
        pack_into('<Q', image, phoff + index * PHDR_SIZE + 32, 0x740)

    # 4. 节头跟随新位置与大小。
    for name, offset, size in (('.dynstr', 0x1a50, 0x5b7), ('.dynamic', 0x84c0, 0x280),
                               ('.relro_padding', 0x8740, 0x8c0)):
        index = sections[name][0]
        pack_into('<QQQ', image, shoff + index * SHDR_SIZE + 16, offset, offset, size)

    result = bytes(image)
    if len(result) != APP_PROCESS64_BYTES:
        raise ValueError('app_process64 注入后长度变化')
    if sha256(result).hexdigest() != APP_PROCESS64_TARGET:
        raise ValueError(f'app_process64 注入结果不符 {sha256(result).hexdigest()}')
    return result


def payload():
    files = {}
    for path, (source, expected) in FILES.items():
        data = source.read_bytes()
        if sha256(data).hexdigest() != expected:
            raise ValueError(f'SHA-256 mismatch: {source}')
        files[path] = data
    return files


def plan():
    files = payload()
    return {'system': {
        'added': {path: {'sha256': sha256(data).hexdigest(), 'bytes': len(data)}
                  for path, data in sorted(files.items())},
        'modified': {APP_PROCESS64: {
            'source_sha256': APP_PROCESS64_SOURCE,
            'target_sha256': APP_PROCESS64_TARGET,
            'bytes': APP_PROCESS64_BYTES,
        }},
        'bytes': sum(map(len, files.values())),
    }}


def apply_system(tree, nodes):
    tree = Path(tree)
    files = payload()
    if APP_PROCESS64 not in nodes:
        raise ValueError(f'缺少节点 {APP_PROCESS64}')
    target = patch_app_process64((tree / APP_PROCESS64).read_bytes())
    for path in files:
        if path in nodes or (tree / path).exists():
            raise FileExistsError(path)
    for path in (APP_PROCESS64, *files):
        for parent in Path(path).parents:
            if (tree / parent).is_symlink():
                raise ValueError(f'Symlink in destination: {parent}')
        if (tree / path).is_symlink():
            raise ValueError(f'Symlink in destination: {path}')
    (tree / APP_PROCESS64).write_bytes(target)
    nodes[APP_PROCESS64] = nodes[APP_PROCESS64][0], len(target)
    for path, data in files.items():
        for parent in reversed(Path(path).parents):
            if str(parent) not in nodes:
                (tree / parent).mkdir()
                nodes[str(parent)] = nodes[str(parent.parent)][0], 0
        parent_node = nodes[str(Path(path).parent)][0]
        with (tree / path).open('xb') as out:
            out.write(data)
        nodes[path] = replace(parent_node, mode=0o100644), len(data)
    return sorted(files)
