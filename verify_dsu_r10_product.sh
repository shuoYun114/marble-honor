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
mount -t erofs -o "$options" work/dsu/r9/product.img "$root/before"
mount -t erofs -o "$options" work/dsu/r10/product.img "$root/after"
python3 -B - "$root" <<'PY'
import hashlib
import json
from pathlib import Path
import stat
import sys

from prepare_dsu_r7_product import LABEL
from prepare_dsu_r10_product import ADDED_PATHS, APK, APK_PATH, APP_DIR, PERMISSION_PATH, PERMISSION_XML, WORK
from verify_bridge import inventory

root = Path(sys.argv[1])
before, after = root / 'before', root / 'after'
original, current = inventory(before), inventory(after)
added = sorted(current.keys() - original.keys())
differences = sorted(path for path, record in original.items() if current.get(path) != record)
if added != ADDED_PATHS or differences:
    raise ValueError(f'Unexpected added paths {added} or changes {differences}')
for path, data in ((APK_PATH, APK.read_bytes()), (PERMISSION_PATH, PERMISSION_XML)):
    if (after / path).read_bytes() != data:
        raise ValueError(f'Unexpected file content for {path}')
for path in ADDED_PATHS:
    mode = stat.S_IFDIR | 0o755 if path == APP_DIR else stat.S_IFREG | 0o644
    if current[path][:3] != (mode, 0, 0) or current[path][4] != {'security.selinux': LABEL.encode().hex()}:
        raise ValueError(f'Unexpected metadata for {path}')
image = WORK / 'product.img'
with image.open('rb') as stream:
    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
report = {'sha256': digest, 'bytes': image.stat().st_size, 'paths_compared': len(original),
          'added_paths': added, 'unrelated_differences': differences}
(WORK / 'product-verification.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
PY
