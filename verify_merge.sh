#!/usr/bin/env bash
# Compare representative boot files and each integrated Honor filesystem with the source images.
set -euo pipefail
cd "$(dirname "$0")"
m=$(mktemp -d)
mkdir "$m"/{root,merged}
cleanup() {
    umount -R "$m/root" 2>/dev/null || true
    umount "$m/merged" 2>/dev/null || true
    rmdir "$m/root" "$m/merged" "$m"
}
trap cleanup EXIT
opts=loop,ro,nosuid,nodev,noexec
mount -t erofs -o "$opts" work/honor/system.img "$m/root"
for partition in product_h preas cust; do
    mount -t erofs -o "$opts" "work/honor/$partition.img" "$m/root/$partition"
done
mount -t erofs -o "$opts" work/merge/system.full.img "$m/merged"
python3 - "$m" <<'PY'
from pathlib import Path
import json, sys
from verify_bridge import inventory
root = Path(sys.argv[1]); expected = inventory(root/'root'); result = inventory(root/'merged')
errors = [p for p in expected.keys() | result.keys() if expected.get(p) != result.get(p)]
record = {'paths_checked':len(expected), 'mismatches':len(errors), 'examples':sorted(errors)[:12]}
print(json.dumps(record, indent=2))
Path('work/merge/readback.json').write_text(json.dumps(record, indent=2)+'\n')
sys.exit(bool(errors))
PY
