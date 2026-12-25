#!/usr/bin/env bash
# Build the r30 vendor correction from the verified r29 image.
set -euo pipefail
cd -- "$(dirname -- "$0")"
archive=DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r30-ric-ufs.zip
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --ric-ufs --verify
fi
if (( EUID != 0 )); then
    printf 'Run as root in WSL for read-only EROFS mounting.\n' >&2
    exit 1
fi
work=work/dsu/r30
mkdir -p -- "$work"
exec 9>>"$work/build.lock"
flock -n 9
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --ric-ufs --verify
fi
python3 -B -m unittest discover 2>&1 | tee "$work/tests.log"
scratch=$(mktemp -d -- /var/tmp/marble-r30.XXXXXXXX)
staging=$(mktemp -d -- "$work/.vendor.XXXXXXXX")
trap 'rm -rf -- "$scratch" "$staging"' EXIT
unshare --mount --propagation private bash -s -- "$scratch" <<'NAMESPACE'
set -euo pipefail
scratch=$1
mkdir -- "$scratch/before"
trap 'if mountpoint -q "$scratch/before"; then umount -- "$scratch/before"; fi' EXIT
exec 3<work/dsu/r27/vendor.img
baseline=/proc/$$/fd/3
identity=$(python3 -B - "$baseline" <<'PY'
from pathlib import Path
import sys
from build_dsu import r29_inputs
from inspect_dsu_inputs import verify_image
_, verified, _ = r29_inputs(verify=True)
pin = verified['vendor_a']
verify_image(Path(sys.argv[1]), 'r29 vendor', pin['bytes'], pin['sha256'])
PY
)
mount -t erofs -o loop,ro,nodev,nosuid,noexec "$baseline" "$scratch/before"
tar --format=pax --numeric-owner --xattrs '--xattrs-include=*' --selinux \
    -cf "$scratch/before.tar" -C "$scratch/before" .
python3 -B - "$scratch" "$baseline" "$identity" <<'PY'
from pathlib import Path
import sys
from inspect_dsu_inputs import image_identity
from prepare_dsu_r18 import replace_tar_entry
from stage_r30_ric import BIN_PATH, patch_ric
root, baseline = map(Path, sys.argv[1:3])
replace_tar_entry(root / 'before.tar', root / 'vendor.tar', BIN_PATH, patch_ric)
if ' '.join(map(str, image_identity(baseline.stat()))) != sys.argv[3]:
    raise ValueError('The r29 vendor image changed during staging')
PY
NAMESPACE
mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T32 --preserve-mtime --quiet \
    "$scratch/vendor.img" "$scratch/vendor.tar"
cp -- "$scratch/vendor.img" "$staging/vendor.img"
cmp -- "$scratch/vendor.img" "$staging/vendor.img"
mv -T -- "$staging/vendor.img" "$work/vendor.img"
unshare --mount --propagation private bash verify_dsu_r18.sh vendor r30
python3 -Bu build_dsu.py --ric-ufs
