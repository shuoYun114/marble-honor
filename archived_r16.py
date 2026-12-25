"""Verify the five r16 partition pins recorded in the r17 input inventory.

The surviving evidence covers image contents only. It cannot verify an archive.
"""

import hashlib
import json
from pathlib import Path
import re
import stat


ROOT = Path(__file__).resolve().parent
CHUNK_SIZE = 4 << 20
_INVENTORY = ('work/dsu/r17/dsu-inputs.json', 167917,
              '93692f8c0592069509a63831200f99a0d97fe7addb30986f3eb55f096b22e451')
# Original image and independent report (path, byte count, SHA-256 of raw JSON).
_PARTITIONS = {
    'system': ('work/dsu/r15/system.img', 'work/dsu/r15/system-verification.json', 259,
               '07935a868af48b3113621c6d082fdd0ff2f4a4a680e04109bae1dc627eb3d957'),
    'system_ext': ('work/dsu/r5/system_ext.img', 'work/dsu/r5/system-ext-verification.json', 197,
                   '95fc4489e7760278cd7271e96c93482f561fd2798a49b1e26cbc0d4116a3bb86'),
    'product': ('work/dsu/r16/product.img', 'work/dsu/r16/product-verification.json', 242,
                'bf5d3ad07ea8b031101ca03a5e2061d25158ae47036aacc3536eb2f255a8cdcc'),
    'vendor': ('work/dsu/r16/vendor.img', 'work/dsu/r16/vendor-verification.json', 393,
               '78e3a2ab570b34abbfce474067cfd774359c298684a3689623900f093ec641f4'),
    'odm': ('work/base/odm.img', 'inputs-and-images.json', 1702,
            '068621de9d7bd9d5de5da05873696452550bb38468fda69d4fafc6311236fd2b'),
}


def _identity(path, size):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size != size:
        raise ValueError(f'{path}: expected a regular {size}-byte file')
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns


def _report(source, size, digest):
    path = ROOT / source
    _identity(path, size)
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f'{source}: report SHA-256 mismatch')
    return json.loads(raw)


def _entry(record, image):
    size, digest = record.get('bytes'), record.get('sha256')
    if (type(size) is not int or size <= 0 or not isinstance(digest, str)
            or not re.fullmatch('[0-9a-f]{64}', digest)):
        raise ValueError(f'{image}: invalid partition pin')
    return {'bytes': size, 'sha256': digest}


def _verify_image(image, entry):
    path = ROOT / image
    before = _identity(path, entry['bytes'])
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        while block := stream.read(CHUNK_SIZE):
            digest.update(block)
    if before != _identity(path, entry['bytes']):
        raise ValueError(f'{image}: file changed during verification')
    if digest.hexdigest() != entry['sha256']:
        raise ValueError(f'{image}: image SHA-256 mismatch')


def r16_entries():
    """Return only verified partition sizes and digests, or fail on any discrepancy."""
    images = _report(*_INVENTORY)['images']
    if {key for key in images if key.startswith('r16_')} != {f'r16_{name}' for name in _PARTITIONS}:
        raise ValueError('Unexpected r16 partition set')

    entries = {}
    for name, (image, *source) in _PARTITIONS.items():
        record = images[f'r16_{name}']
        if record.get('image') != image:
            raise ValueError(f'{image}: unexpected image path in r17 inventory')
        entry = _entry(record, image)
        other = _report(*source)
        if name == 'odm':
            other = other['artifacts'][image.replace('/', '\\')]
        if _entry(other, image) != entry:
            raise ValueError(f'{image}: partition reports disagree')
        entries[f'{name}.img'] = entry

    # Check all report pins before reading the multi-gigabyte images.
    for name, (image, *_) in _PARTITIONS.items():
        _verify_image(image, entries[f'{name}.img'])
    return {'entries': entries}
