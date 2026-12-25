#!/usr/bin/env bash
# Compare the slim EROFS to the exact donor trees and the declared slim changes.
set -euo pipefail
cd "$(dirname "$0")"
scratch=$(mktemp -d)
mkdir "$scratch"/{original,slim}
cleanup() {
    umount -R "$scratch/original" 2>/dev/null || true
    umount "$scratch/slim" 2>/dev/null || true
    rmdir "$scratch/original" "$scratch/slim" "$scratch"
}
trap cleanup EXIT
opts=loop,ro,nosuid,nodev,noexec
mount -t erofs -o "$opts" work/honor/system.img "$scratch/original"
for part in product_h preas cust; do
    mount -t erofs -o "$opts" "work/honor/$part.img" "$scratch/original/$part"
done
mount -t erofs -o "$opts" work/slim/system.img "$scratch/slim"
python3 -B - "$scratch" <<'PY'
from pathlib import Path
import json, sys
from prepare_slim import FCM, OMIT
from verify_bridge import fingerprint

scratch = Path(sys.argv[1])
original = scratch/'original'
slim = scratch/'slim'
expected = {'.': original}
for path in original.rglob('*'):
    relative = path.relative_to(original).as_posix()
    if not any(relative == entry or relative.startswith(entry + '/') for entry in OMIT):
        expected[relative] = path
actual = {'.': slim, **{path.relative_to(slim).as_posix():path for path in slim.rglob('*')}}
expected_keys = set(expected) | {FCM}
changes = sorted(expected_keys ^ set(actual))
mismatches = [name for name in sorted(set(expected) & set(actual))
              if fingerprint(expected[name]) != fingerprint(actual[name])]
matrix_ok = FCM in actual and actual[FCM].read_bytes() == (Path('fcm/overlay') / FCM).read_bytes()
report = {'paths_compared': len(set(expected) & set(actual)), 'path_differences': len(changes),
          'retained_path_mismatches': len(mismatches), 'matrix_bytes_match': matrix_ok,
          'path_examples': changes[:15], 'mismatch_examples': mismatches[:15]}
print(json.dumps(report, indent=2))
Path('work/slim/filesystem-readback.json').write_text(json.dumps(report, indent=2)+'\n')
sys.exit(bool(changes or mismatches or not matrix_ok))
PY
