#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
root=$(mktemp -d)
mkdir "$root"/{before,after}
cleanup() {
    umount "$root/after" 2>/dev/null || true
    umount "$root/before" 2>/dev/null || true
    rmdir "$root"/{before,after} "$root"
}
trap cleanup EXIT
opts=loop,ro,nodev,nosuid,noexec
mount -t erofs -o "$opts" work/dsu/r3/vendor.img "$root/before"
mount -t erofs -o "$opts" work/dsu/r16/vendor.img "$root/after"
python3 -B - "$root" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

from patch_dsu_r16_vendor import FILES, OUTPUT, SOURCE, SOURCE_SHA256, adjust
from verify_bridge import fingerprint

root = Path(sys.argv[1])
for path, (_, _, obsolete) in FILES.items():
    before = root / 'before' / path
    after = root / 'after' / path
    if after.read_bytes() != adjust(before.read_bytes(), obsolete):
        raise ValueError(f'Incorrect init content at {path}')
    old, new = fingerprint(before), fingerprint(after)
    if old[:3] != new[:3] or old[4] != new[4]:
        raise ValueError(f'Init permissions or security attributes changed at {path}')

source_digest = hashlib.sha256()
image_digest = hashlib.sha256()
with SOURCE.open('rb') as source, OUTPUT.open('rb') as image:
    def compare_until(end):
        while source.tell() < end:
            length = min(8 << 20, end - source.tell())
            block = source.read(length)
            if len(block) != length or image.read(length) != block:
                raise ValueError('Vendor image differs outside the selected inline extents')
            source_digest.update(block)
            image_digest.update(block)

    for offset, length, obsolete in sorted(FILES.values()):
        if offset < source.tell():
            raise ValueError('Overlapping inline extents')
        compare_until(offset)
        old, new = source.read(length), image.read(length)
        if len(old) != length or new != adjust(old, obsolete):
            raise ValueError(f'Inline extent differs at {offset}')
        source_digest.update(old)
        image_digest.update(new)
    compare_until(SOURCE.stat().st_size)
    if image.read(1):
        raise ValueError('Vendor image size grew')
if source_digest.hexdigest() != SOURCE_SHA256:
    raise ValueError('Unexpected source vendor image')
report = {'sha256': image_digest.hexdigest(), 'bytes': OUTPUT.stat().st_size,
          'modified_paths': sorted(FILES), 'unrelated_differences': []}
OUTPUT.with_name('vendor-verification.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
PY
