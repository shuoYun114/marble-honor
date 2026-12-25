#!/usr/bin/env bash
# Read back the exact patched JAR and confirm stale compilation artifacts are gone.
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
options=loop,ro,nodev,nosuid,noexec
mount -t erofs -o "$options" work/slim/system.img "$root/before"
mount -t erofs -o "$options" work/dsu/r4/system.img "$root/after"
python3 -B - "$root" <<'PY'
from pathlib import Path
import hashlib
import json
import sys
from prepare_dsu_r4_system import JAR, STALE, WORK
from verify_bridge import inventory

root = Path(sys.argv[1])
before, after = root / 'before', root / 'after'
if (after / JAR).read_bytes() != (WORK / 'services-magic.patched.jar').read_bytes():
    raise ValueError('Mounted services-magic.jar differs from the patched JAR')
if any((after / path).exists() or not (before / path).is_file() for path in STALE):
    raise ValueError('Unexpected services-magic ART sidecars')
original = inventory(before)
result = inventory(after)
jar_before = original.pop(JAR)
jar_after = result.pop(JAR)
if jar_before[:3] != jar_after[:3] or jar_before[4] != jar_after[4]:
    raise ValueError('services-magic.jar ownership, permissions, or security attributes changed')
for path in STALE:
    original.pop(path)
differences = sorted(path for path in original.keys() | result.keys() if original.get(path) != result.get(path))
if differences:
    raise ValueError(f'Unrelated filesystem differences: {differences[:30]}')
image = WORK / 'system.img'
with image.open('rb') as stream:
    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
result = {'sha256': digest, 'bytes': image.stat().st_size, 'modified_path': JAR,
          'removed_artifacts': sorted(STALE), 'unrelated_differences': differences,
          'paths_compared': len(original) + 1}
(WORK / 'system-verification.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
PY
