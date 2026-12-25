#!/usr/bin/env bash
# Run via WSL in a private mount namespace.
set -euo pipefail
cd "$(dirname "$0")"
scratch=$(mktemp -d)
mkdir "$scratch"/{base,patched}
cleanup() {
    umount "$scratch/patched" 2>/dev/null || true
    umount "$scratch/base" 2>/dev/null || true
    rmdir "$scratch"/{base,patched} "$scratch"
}
trap cleanup EXIT
options=loop,ro,nodev,nosuid,noexec
mount -t erofs -o "$options" work/base/vendor.img "$scratch/base"
mount -t erofs -o "$options" work/dsu/r3/vendor.img "$scratch/patched"
python3 -B - "$scratch" <<'PY'
import hashlib
import json
from pathlib import Path
import sys
from patch_dsu_vendor_extent import BLOCK_BYTES, NEW, OFFSET, OLD, OUTPUT, SOURCE, SOURCE_DIGEST
from verify_bridge import fingerprint

root = Path(sys.argv[1])
original = root / 'base' / 'build.prop'
patched = root / 'patched' / 'build.prop'
before = fingerprint(original)
after = fingerprint(patched)
assert before[:3] == after[:3] and before[4] == after[4]
assert original.read_bytes().replace(OLD, NEW, 1) == patched.read_bytes()
assert [line.split(b'=', 1)[1].strip() for line in patched.read_bytes().splitlines()
        if line.startswith(b'ro.zygote=')] == [b'zygote64']
base_digest = hashlib.sha256()
patched_digest = hashlib.sha256()
with SOURCE.open('rb') as base, OUTPUT.open('rb') as image:
    base_prefix = base.read(OFFSET + BLOCK_BYTES)
    patched_prefix = image.read(OFFSET + BLOCK_BYTES)
    assert len(base_prefix) == len(patched_prefix) == OFFSET + BLOCK_BYTES
    assert base_prefix[:OFFSET] == patched_prefix[:OFFSET]
    assert base_prefix[OFFSET:] != patched_prefix[OFFSET:]
    base_digest.update(base_prefix)
    patched_digest.update(patched_prefix)
    while True:
        block = base.read(8 << 20)
        assert block == image.read(8 << 20), 'Image differs outside the build.prop extent'
        if not block:
            break
        base_digest.update(block)
        patched_digest.update(block)
assert base_digest.hexdigest() == SOURCE_DIGEST
result = {'sha256': patched_digest.hexdigest(), 'bytes': OUTPUT.stat().st_size,
          'verified_extent_offset': OFFSET, 'verified_extent_bytes': BLOCK_BYTES,
          'filesystem_differences': ['build.prop'], 'zygote': 'zygote64'}
Path('work/dsu/r3/vendor-verification.json').write_text(json.dumps(result, indent=2)+'\n')
print(json.dumps(result, indent=2))
PY
