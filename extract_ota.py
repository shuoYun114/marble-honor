"""Read an Android full OTA directly from a stored ZIP entry; verify each output image."""
import argparse
import bz2
from collections import Counter, defaultdict
import hashlib
import json
import lzma
from pathlib import Path
import struct
import zipfile


def varint(data, pos):
    value = 0
    for shift in range(0, 70, 7):
        byte = data[pos]
        pos += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, pos
    raise ValueError('invalid protobuf integer')


def fields(data):
    result = defaultdict(list)
    pos = 0
    while pos < len(data):
        key, pos = varint(data, pos)
        wire = key & 7
        if wire == 0:
            value, pos = varint(data, pos)
        elif wire == 2:
            size, pos = varint(data, pos)
            value = data[pos:pos+size]
            pos += size
        else:
            raise ValueError(f'unsupported protobuf wire type {wire}')
        result[key >> 3].append(value)
    return result


def extract_image(stream, offset, part, path, block):
    info = fields(part[7][0]); size = info[1][0]; expected = info[2][0].hex()
    tmp = path.with_suffix('.partial')
    with tmp.open('w+b') as out:
        out.truncate(size)
        for raw in part[8]:
            operation = fields(raw)
            op = operation[1][0]
            extents = [fields(ext) for ext in operation[6]]
            length = sum(ext[2][0]*block for ext in extents)
            if op in (6, 7):  # ZERO or DISCARD on a freshly zeroed output
                continue
            stream.seek(offset + operation.get(2, [0])[0]); data = stream.read(operation[3][0])
            if 8 in operation and hashlib.sha256(data).digest() != operation[8][0]:
                raise ValueError('operation SHA-256 mismatch')
            if op == 1:
                data = bz2.decompress(data)
            elif op == 8:
                data = lzma.decompress(data)
            elif op != 0:
                raise ValueError(f'unsupported operation {op}')
            if len(data) != length:
                raise ValueError('extent length mismatch')
            cursor = 0
            for ext in extents:
                count = ext[2][0]*block
                out.seek(ext[1][0]*block); out.write(data[cursor:cursor+count]); cursor += count
        out.seek(0)
        if hashlib.file_digest(out, 'sha256').hexdigest() != expected:
            raise ValueError(f'{path.name}: partition SHA-256 mismatch')
    tmp.replace(path)
    print(f'{path.name} {size} {expected}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path); parser.add_argument('directory', type=Path); parser.add_argument('parts', nargs='*')
    args = parser.parse_args(); args.directory.mkdir(exist_ok=True, parents=True)
    with zipfile.ZipFile(args.archive) as z, args.archive.open('rb') as stream:
        header = z.getinfo('payload.bin'); stream.seek(header.header_offset)
        local = stream.read(30)
        if local[:4] != b'PK\x03\x04' or header.compress_type != zipfile.ZIP_STORED:
            raise ValueError('a stored payload.bin is required')
        stream.seek(sum(struct.unpack_from('<HH', local, 26)), 1)
        magic, version, msize, sigsize = struct.unpack('>4sQQI', stream.read(24))
        if (magic, version) != (b'CrAU', 2):
            raise ValueError('not an Android v2 OTA payload')
        manifest = fields(stream.read(msize)); offset = stream.tell()+sigsize
        block = manifest.get(3, [4096])[0]; inventory = {}
        partitions = {}
        for record in manifest[13]:
            part = fields(record); name = part[1][0].decode(); partitions[name] = part
            info = fields(part[7][0]); counts = Counter(fields(o)[1][0] for o in part[8]); inventory[name] = {'size':info[1][0], 'sha256':info[2][0].hex(), 'operations':dict(counts)}
        (args.directory/'payload-inventory.json').write_text(json.dumps(inventory, indent=2)+'\n')
        for name in args.parts:
            extract_image(stream, offset, partitions[name], args.directory/(name+'.img'), block)

if __name__ == '__main__':
    main()
