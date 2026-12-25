"""Read LP metadata and compare partitions through the Android sparse container."""
import argparse
from bisect import bisect_right
import hashlib
import json
from pathlib import Path
import struct
import sys

from layout.analyze import read_metadata


class SparseImage:
    def __init__(self, path):
        self.file = path.open('rb')
        header = struct.unpack('<I4H4I', self.file.read(28))
        magic, major, minor, header_size, chunk_size, block, blocks, count, _ = header
        if (magic, major, minor) != (0xed26ff3a, 1, 0) or header_size < 28 or chunk_size < 12:
            raise ValueError('unsupported Android sparse header')
        self.file.seek(header_size)
        self.position = 0
        self.starts = []
        self.chunks = []
        end = 0
        for _ in range(count):
            kind, _, length, size = struct.unpack('<HHII', self.file.read(12))
            payload = self.file.tell() + chunk_size - 12
            byte_count = length * block
            expected = {0xcac1: byte_count, 0xcac2: 4, 0xcac3: 0, 0xcac4: 4}[kind]
            if size != chunk_size + expected or (kind == 0xcac4 and length):
                raise ValueError('invalid sparse chunk size')
            if length:
                self.starts.append(end)
                end += byte_count
                self.file.seek(payload)
                data = self.file.read(4) if kind == 0xcac2 else bytes(4)
                self.chunks.append((end, kind, payload, data))
            self.file.seek(payload + expected)
        if end != block * blocks or self.file.tell() != path.stat().st_size:
            raise ValueError('sparse image length mismatch')
        self.size = end

    def seek(self, pos):
        self.position = pos

    def read(self, length):
        result = bytearray()
        stop = min(self.position + length, self.size)
        while self.position < stop:
            index = bisect_right(self.starts, self.position) - 1
            end, kind, payload, fill = self.chunks[index]
            count = min(stop, end) - self.position
            relative = self.position - self.starts[index]
            if kind == 0xcac1:
                self.file.seek(payload + relative)
                data = self.file.read(count)
                if len(data) != count:
                    raise ValueError('truncated RAW chunk')
            else:
                shift = relative % 4
                data = (fill * ((count + shift + 3) // 4))[shift:shift+count]
            result.extend(data)
            self.position += count
        return result


def verify(path, root, policy_bridge=False):
    source_images = {name: root/f'work/base/{name}.img' for name in ('odm', 'vendor', 'vendor_dlkm')}
    source_images.update(system=root/'work/slim/system.img', system_ext=root/'candidate/system_ext.img', product=root/'work/honor/product.img')
    if policy_bridge:
        source_images['system_ext'] = root/'work/slim/bridge/system_ext.img'
    return verify_sources(path, root, source_images)


def verify_sources(path, root, source_images):
    if set(source_images) != {'system', 'system_ext', 'product', 'vendor', 'odm', 'vendor_dlkm'}:
        raise ValueError('six distinct LP sources required')
    reader = SparseImage(path)
    try:
        return _compare_sources(reader, root, source_images)
    finally:
        reader.file.close()


def _compare_sources(reader, root, source_images):
    metadata, (parts, extents, groups, devices) = read_metadata(reader)
    base_report = json.loads((root/'layout/report.json').read_text())['target']
    if metadata['header_flags'] != base_report['header_flags'] or reader.size != base_report['file_and_device_bytes']:
        raise ValueError('LP device geometry differs from the base')
    if metadata['logical_block_bytes'] != 4096 or metadata['metadata_slots'] != 3 or len(devices) != 1:
        raise ValueError('unexpected logical block or metadata slot geometry')
    start_sector, alignment, offset, capacity, label, _ = devices[0]
    if (start_sector * 512, alignment, offset, capacity, label.rstrip(b'\0')) != (1048576, 1048576, 0, reader.size, b'super'):
        raise ValueError('unexpected super block device')
    devices_groups = {label.rstrip(b'\0').decode(): maximum for label, _, maximum in groups}
    if devices_groups != {label: row['maximum_bytes'] for label, row in base_report['groups'].items()}:
        raise ValueError('unexpected dynamic partition groups')
    items = {}
    ranges = []
    for label, attrs, first, count, group_index in parts:
        name = label.rstrip(b'\0').decode()
        part, slot = name.rsplit('_', 1)
        group_name = groups[group_index][0].rstrip(b'\0').decode()
        if part not in source_images or name in items or attrs != 1 or group_name != 'qti_dynamic_partitions_' + slot:
            raise ValueError(f'unexpected partition {name}')
        if slot == 'b' and count == 0:
            items[name] = {'bytes': 0}
            continue
        if slot != 'a' or count != 1:
            raise ValueError(f'unexpected extents in {name}')
        sectors, kind, sector, device = extents[first]
        size = sectors * 512
        position = sector * 512
        if kind or device or position % alignment or position < start_sector * 512 or position + size > reader.size:
            raise ValueError(f'invalid extent in {name}')
        if size != source_images[part].stat().st_size:
            raise ValueError(f'partition length differs in {name}')
        ranges.append((position, position + size))
        digest = hashlib.sha256()
        reader.seek(position)
        with source_images[part].open('rb') as original:
            for _ in range(0, size, 8 << 20):
                expected = original.read(8 << 20)
                if reader.read(len(expected)) != expected:
                    raise ValueError(f'partition bytes differ in {name}')
                digest.update(expected)
        items[name] = {'bytes': size, 'sha256': digest.hexdigest(), 'offset':position}
        print(f'{name} matched {size} bytes', file=sys.stderr, flush=True)
    ranges.sort()
    if len(items) != 12 or any(left[1] > right[0] for left, right in zip(ranges, ranges[1:])):
        raise ValueError('invalid partition layout')
    return {'verification': 'all six populated LP partitions matched their source images byte for byte', 'expanded_super_bytes':reader.size,
            'unallocated_bytes_including_alignment_gaps': reader.size - start_sector * 512 - sum(x['bytes'] for x in items.values()),
            'free_tail_bytes': reader.size - ranges[-1][1], 'metadata': metadata, 'partitions': items}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--policy-bridge', action='store_true')
    args = parser.parse_args()
    image = args.image
    report = verify(image, Path(__file__).resolve().parent, args.policy_bridge)
    with image.open('rb') as stream:
        report['sparse_sha256'] = hashlib.file_digest(stream, 'sha256').hexdigest()
    print(json.dumps(report, indent=2))
