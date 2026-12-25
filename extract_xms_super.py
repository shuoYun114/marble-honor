"""Extract selected slot-A partition images from the local XMS release ZIP."""

import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import tempfile
import zipfile
import zlib

from layout.analyze import SECTOR, name, read_metadata, require

REFERENCE = Path(__file__).resolve().parent / 'work/dsu/xms-reference'
DEFAULT_ZIP = REFERENCE / 'MAGICOS11-v.2.0-marble-17-GustyxPower.zip'
DEFAULT_OUTPUT = REFERENCE / 'partitions'
DEFAULT_PARTITIONS = ('system', 'vendor')
PARTITIONS = (*DEFAULT_PARTITIONS, 'odm')
SUPER_MEMBER = 'images/super.img'
SUPER_SIZE = 9_663_676_416
SUPER_CRC = 0x42124283
# The LP geometry and every metadata copy fit before the first logical sector.
METADATA_PREFIX = 1 << 20
CHUNK_SIZE = 8 << 20


def read_layout(prefix, capacity, selected):
    metadata, (partitions, extents, groups, devices) = read_metadata(io.BytesIO(prefix))
    require(metadata['identical_metadata_copies_verified'] == 6, 'Expected six LP metadata copies')
    require(len(devices) == 1, 'Expected one LP block device')
    first_sector, alignment, alignment_offset, device_size, label, _ = devices[0]
    block = metadata['logical_block_bytes']
    first_byte = first_sector * SECTOR
    require(device_size == capacity and name(label) == 'super', 'LP device differs from ZIP member')
    require(block >= SECTOR and block % SECTOR == 0 and alignment > 0 and alignment % block == 0
            and alignment_offset == 0 and first_byte % alignment == 0
            and metadata['metadata_reserved_end_exclusive_bytes'] <= len(prefix) <= first_byte <= capacity,
            'Invalid LP block geometry or capacity')

    # Check all physical ranges so an unselected partition cannot alias a selected image.
    physical = []
    for sectors, kind, sector, device in extents:
        offset, size = sector * SECTOR, sectors * SECTOR
        require(kind == 0 and device == 0 and size > 0 and size % block == 0
                and offset % alignment == 0 and first_byte <= offset <= capacity - size,
                'Invalid linear extent in XMS super')
        physical.append((offset, size))
    ranges = sorted(physical)
    require(all(offset + size <= next_offset
                for (offset, size), (next_offset, _) in zip(ranges, ranges[1:])),
            'Overlapping LP extents')

    by_name = {}
    claimed = set()
    for label, _, first, count, group in partitions:
        partition = name(label)
        require(partition not in by_name and first + count <= len(extents) and group < len(groups),
                f'Invalid LP partition record for {partition}')
        indices = range(first, first + count)
        require(claimed.isdisjoint(indices), f'Shared LP extents in {partition}')
        claimed.update(indices)
        by_name[partition] = physical[first:first + count]

    jobs = []
    for partition in selected:
        lp_name = partition + '_a'
        part_extents = by_name.get(lp_name, [])
        require(len(part_extents) == 1, f'{lp_name} must have one complete linear extent')
        offset, size = part_extents[0]
        jobs.append((offset, size, partition))
    return metadata, sorted(jobs)


def transfer(source, size, destination=None):
    """Read exactly size bytes, optionally copying and hashing them."""
    digest = hashlib.sha256() if destination is not None else None
    while size:
        chunk = source.read(min(size, CHUNK_SIZE))
        require(chunk, f'Truncated {SUPER_MEMBER}')
        if destination is not None:
            destination.write(chunk)
            digest.update(chunk)
        size -= len(chunk)
    return digest.hexdigest() if digest is not None else None


def extract(zip_path, output, partitions=DEFAULT_PARTITIONS):
    """Verify the XMS super member, publish a fresh directory, and return its report."""
    zip_path, output = Path(zip_path), Path(output)
    selected = tuple(partitions)
    require(selected and len(set(selected)) == len(selected) and set(selected) <= set(PARTITIONS),
            f'Select distinct partitions from {", ".join(PARTITIONS)}')
    require(not output.exists() and not output.is_symlink(), f'Output already exists: {output}')

    with zipfile.ZipFile(zip_path) as archive:
        matches = [entry for entry in archive.infolist() if entry.filename == SUPER_MEMBER]
        require(len(matches) == 1, f'Expected exactly one {SUPER_MEMBER} in the ZIP')
        member = matches[0]
        require((member.file_size, member.CRC) == (SUPER_SIZE, SUPER_CRC),
                f'Unexpected size or CRC for {SUPER_MEMBER}')

        with archive.open(member) as source:
            prefix = source.read(METADATA_PREFIX)
            require(len(prefix) == METADATA_PREFIX, f'Truncated LP prefix in {SUPER_MEMBER}')
            metadata, jobs = read_layout(prefix, member.file_size, selected)
            output.parent.mkdir(parents=True, exist_ok=True)
            needed = sum(size for _, size, _ in jobs)
            require(shutil.disk_usage(output.parent).free >= needed,
                    f'Insufficient space for {needed} bytes in {output.parent}')

            with tempfile.TemporaryDirectory(prefix='.xms-extract-', dir=output.parent) as temp:
                pending = Path(temp) / 'partitions'
                pending.mkdir()
                position = len(prefix)
                images = {}
                for offset, size, partition in jobs:
                    transfer(source, offset - position)
                    filename = partition + '.img'
                    with (pending / filename).open('wb') as image:
                        digest = transfer(source, size, image)
                    images[partition + '_a'] = {
                        'file': filename, 'offset': offset, 'bytes': size, 'sha256': digest,
                    }
                    position = offset + size

                # ZipExtFile checks the member CRC at EOF, including skipped bytes and the tail.
                transfer(source, member.file_size - position)
                require(not source.read(1), f'Unexpected data at end of {SUPER_MEMBER}')
                require(not output.exists() and not output.is_symlink(), f'Output already exists: {output}')
                pending.rename(output)

    return {'member': SUPER_MEMBER, 'bytes': member.file_size, 'crc32': f'{member.CRC:08x}',
            'metadata': metadata, 'output': str(output), 'partitions': images}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=DEFAULT_ZIP, help='local XMS ZIP path')
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT, help='new directory for partition images')
    parser.add_argument('--partitions', nargs='+', choices=PARTITIONS, default=DEFAULT_PARTITIONS,
                        help='slot-A partitions to extract (default: system vendor)')
    args = parser.parse_args()
    try:
        report = extract(args.input, args.output, args.partitions)
    except (OSError, ValueError, EOFError, zipfile.BadZipFile, zlib.error) as exc:
        parser.exit(1, f'{parser.prog}: {exc}\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
