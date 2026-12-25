"""Correct the active donor framework overlay using the verified marble cutout geometry."""
import argparse
import hashlib
from pathlib import Path
import struct
import zipfile

DONOR_PATHS = (b'M-27,0h53v101h-53', b'M-35.5,0h71v135h-71')
MARBLE_PATH = b'M-28,0h56v94h-56z'
MARBLE_HEIGHT = 94


def dimension(pixels):
    return struct.pack('<HBBI', 8, 0, 5, pixels << 8)


def patch_table(table):
    for original in DONOR_PATHS:
        old_length = bytes([len(original)] * 2)
        previous = old_length + original + b'\0'
        if len(MARBLE_PATH) > len(original) or table.count(previous) != 1:
            raise ValueError('Unexpected donor cutout string pool')
        corrected = old_length + MARBLE_PATH.ljust(len(original)) + b'\0'
        table = table.replace(previous, corrected, 1)
    for height in (101, 135):
        previous = dimension(height)
        if table.count(previous) != 2:
            raise ValueError(f'Unexpected number of donor dimensions for {height}px')
        table = table.replace(previous, dimension(MARBLE_HEIGHT))
    return table


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    with zipfile.ZipFile(args.original) as source:
        entries = set(source.namelist())
        if entries - {'resources.arsc', 'AndroidManifest.xml'} != {
            'META-INF/CERT.SF', 'META-INF/CERT.RSA', 'META-INF/MANIFEST.MF'
        } or source.testzip() is not None:
            raise ValueError('Unexpected donor framework overlay contents')
        table = source.read('resources.arsc')
        patched = patch_table(table)
        if len(patched) != len(table):
            raise ValueError('Resource table size changed')
        with zipfile.ZipFile(args.output, 'x') as output:
            output.writestr('AndroidManifest.xml', source.read('AndroidManifest.xml'))
            output.writestr('resources.arsc', patched)
    print(f'Patched resource table SHA-256 {hashlib.sha256(patched).hexdigest()}')


if __name__ == '__main__':
    main()
