"""替换基线 JAR 中一个未压缩的 DEX，保留其他条目、对齐填充和时间戳。"""

from io import BytesIO
from struct import pack_into, unpack_from
from zipfile import ZIP_STORED, ZipFile
from zlib import crc32


def replace_stored_dex(before, name, transform):
    with ZipFile(BytesIO(before)) as jar:
        entry = jar.getinfo(name)
        entries = jar.infolist()
        central = jar.start_dir
        if entry.compress_type != ZIP_STORED or entry.flag_bits or not name.endswith('.dex'):
            raise ValueError(f'{name} 不是无数据描述符的存储条目')
        dex = transform(jar.read(entry))
    local = entry.header_offset
    name_len, extra_len = unpack_from('<HH', before, local + 26)
    start = local + 30 + name_len + extra_len
    size = len(dex)
    delta = size - entry.file_size
    if start % 4 or delta % 4:
        raise ValueError('DEX 未对齐')
    result = bytearray(before)
    fields = crc32(dex), size, size
    pack_into('<III', result, local + 14, *fields)
    result[start:start + entry.file_size] = dex
    offset = central + delta
    for item in entries:
        if result[offset:offset + 4] != b'PK\x01\x02':
            raise ValueError('JAR 中央目录偏移不符')
        if item is entry:
            pack_into('<III', result, offset + 16, *fields)
        elif item.header_offset > local:
            pack_into('<I', result, offset + 42, item.header_offset + delta)
        offset += 46 + sum(unpack_from('<HHH', result, offset + 28))
    if result[offset:offset + 4] != b'PK\x05\x06':
        raise ValueError('JAR 尾部布局不符')
    pack_into('<I', result, offset + 16, central + delta)
    return bytes(result)
