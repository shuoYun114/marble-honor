"""Route the two preload lookups to their existing missing-HAL branch on marble."""
import hashlib
from pathlib import Path
import shutil
import struct
import zipfile
import zlib

ROOT = Path(__file__).resolve().parent / 'work/dsu/r4'
SITES = (0x454E8C, 0x45C9C8)
LOOKUP = bytes.fromhex('7110bee401000c01')
NULL_RESULT = bytes.fromhex('1201000000000000')


def main():
    source = ROOT / 'services-magic.jar'
    target = ROOT / 'services-magic.patched.jar'
    temporary = target.with_suffix('.partial')
    with zipfile.ZipFile(source) as archive:
        dex_entry = archive.getinfo('classes.dex')
        if dex_entry.compress_type != zipfile.ZIP_STORED or dex_entry.flag_bits & 9:
            raise ValueError('Expected stored DEX without a ZIP data descriptor')
        dex = bytearray(archive.read(dex_entry))
    for site in SITES:
        if dex[site:site + len(LOOKUP)] != LOOKUP or dex[site + len(LOOKUP):site + len(LOOKUP) + 4] != bytes.fromhex('39010800'):
            raise ValueError(f'Unexpected preload lookup at {site:#x}')
        dex[site:site + len(LOOKUP)] = NULL_RESULT
    dex[12:32] = hashlib.sha1(dex[32:]).digest()
    struct.pack_into('<I', dex, 8, zlib.adler32(dex[12:]))
    crc = zlib.crc32(dex)
    shutil.copyfile(source, temporary)
    with temporary.open('r+b') as output:
        output.seek(dex_entry.header_offset)
        header = output.read(30)
        if header[:4] != b'PK\x03\x04':
            raise ValueError('Invalid JAR local entry')
        output.seek(dex_entry.header_offset + 14)
        output.write(struct.pack('<I', crc))
        output.seek(dex_entry.header_offset + 30 + sum(struct.unpack_from('<HH', header, 26)))
        output.write(dex)
        output.seek(-22, 2)
        eocd = output.read(22)
        if eocd[:4] != b'PK\x05\x06' or eocd[-2:] != b'\0\0':
            raise ValueError('Unexpected JAR central directory format')
        output.seek(struct.unpack_from('<I', eocd, 16)[0])
        while True:
            offset = output.tell()
            record = output.read(46)
            if record[:4] != b'PK\x01\x02':
                raise ValueError('Missing classes.dex in JAR central directory')
            name, extra, comment = struct.unpack_from('<HHH', record, 28)
            if output.read(name) == b'classes.dex':
                output.seek(offset + 16)
                output.write(struct.pack('<I', crc))
                break
            output.seek(extra + comment, 1)
    with zipfile.ZipFile(temporary) as archive:
        if archive.testzip() is not None or archive.read('classes.dex') != dex:
            raise ValueError('Modified JAR failed CRC readback')
    temporary.replace(target)
    print(target)


if __name__ == '__main__':
    main()
