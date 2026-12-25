#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
root=$(mktemp -d)
mkdir "$root"/{system-before,system-after,product-before,product-after}
cleanup() {
    for name in product-after product-before system-after system-before; do
        umount "$root/$name" 2>/dev/null || true
        rmdir "$root/$name"
    done
    rmdir "$root"
}
trap cleanup EXIT
opts=loop,ro,nodev,nosuid,noexec
mount -t erofs -o "$opts" work/dsu/r11/system.img "$root/system-before"
mount -t erofs -o "$opts" work/dsu/r15/system.img "$root/system-after"
mount -t erofs -o "$opts" work/dsu/r14/product.img "$root/product-before"
mount -t erofs -o "$opts" work/dsu/r15/product.img "$root/product-after"
python3 -B - "$root" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

from prepare_dsu_r15_product import APK, APK_PATH, RELEASE
from prepare_dsu_r15_system import OVERLAY_PATH, PATCHED, WORK
from verify_bridge import inventory

root = Path(sys.argv[1])
for partition, expected_path, asset in (('system', OVERLAY_PATH, PATCHED), ('product', APK_PATH, APK)):
    previous = inventory(root / f'{partition}-before')
    after = root / f'{partition}-after'
    current = inventory(after)
    modified = sorted(path for path in previous.keys() | current.keys()
                      if previous.get(path) != current.get(path))
    if modified != [expected_path]:
        raise ValueError(f'Unexpected changes in {partition}: {modified[:20]}')
    if (after / expected_path).read_bytes() != asset.read_bytes():
        raise ValueError(f'Incorrect image content at {expected_path}')
    old, new = previous[expected_path], current[expected_path]
    if old[:3] != new[:3] or old[4] != new[4]:
        raise ValueError(f'Permissions or SELinux label changed at {expected_path}')
    image = WORK / f'{partition}.img'
    with image.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    report = {'sha256': digest, 'bytes': image.stat().st_size, 'release': RELEASE,
              'paths_compared': len(previous), 'modified_paths': modified,
              'unrelated_differences': []}
    image.with_name(f'{partition}-verification.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'{partition}: {len(previous)} paths compared, changed {expected_path}', flush=True)
PY
