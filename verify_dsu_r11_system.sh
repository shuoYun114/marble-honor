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
options=loop,ro,nodev,nosuid,noexec
mount -t erofs -o "$options" work/dsu/r4/system.img "$root/before"
mount -t erofs -o "$options" work/dsu/r11/system.img "$root/after"
python3 -B - "$root" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

from prepare_dsu_r11_system import FILES, PROFILE_PATH, WORK, migrate_profiles, migrate_services, verify_profiles
from verify_bridge import inventory

root = Path(sys.argv[1])
before, after = root / 'before', root / 'after'
verify_profiles((after / PROFILE_PATH).read_bytes())
original, current = inventory(before), inventory(after)
differences = sorted(p for p in original.keys() | current.keys() if original.get(p) != current.get(p))
if differences != sorted(FILES | {PROFILE_PATH}):
    raise ValueError(f'Unexpected system differences: {differences[:30]}')
changes = {}
for path in differences:
    source = (before / path).read_bytes()
    if path == PROFILE_PATH:
        expected = migrate_profiles(source)
    else:
        migrated, migrations = migrate_services(source.decode())
        expected = migrated.encode()
        changes[path] = migrations
    if (after / path).read_bytes() != expected:
        raise ValueError(f'Incorrect migrated content for {path}')
    if current[path][:3] != original[path][:3] or current[path][4] != original[path][4]:
        raise ValueError(f'Unexpected file metadata for {path}')
image = WORK / 'system.img'
with image.open('rb') as stream:
    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
report = {'sha256': digest, 'bytes': image.stat().st_size, 'paths_compared': len(original),
          'modified_paths': differences, 'unrelated_differences': [], 'service_migrations': changes}
(WORK / 'system-verification.json').write_text(json.dumps(report, indent=2) + '\n')
print(f'Verified {len(differences)} changed files and {len(original)} total paths')
PY
