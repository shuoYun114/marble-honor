#!/usr/bin/env bash
# Rebuild the r31 vendor image from the audited r30 vendor image.
set -euo pipefail
cd -- "$(dirname -- "$0")"
archive=DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r31-cpuset-boost.zip
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --cpuset-boost --verify
fi
if (( EUID != 0 )); then
    command -v erofsfuse >/dev/null
    command -v fusermount3 >/dev/null
fi
work=work/dsu/r31
mkdir -p -- "$work"
exec 9>>"$work/build.lock"
flock -n 9
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --cpuset-boost --verify
fi
python3 -B -m unittest discover 2>&1 | tee "$work/tests.log"
scratch=$(mktemp -d -- /var/tmp/marble-r31.XXXXXXXX)
staging=$(mktemp -d -- "$work/.vendor.XXXXXXXX")
trap 'rm -rf -- "$scratch" "$staging"' EXIT
stage_vendor=(bash -s -- "$scratch")
if (( EUID == 0 )); then
    stage_vendor=(unshare --mount --propagation private "${stage_vendor[@]}")
fi
"${stage_vendor[@]}" <<'NAMESPACE'
set -euo pipefail
scratch=$1
mkdir -- "$scratch/before"
unmount=(umount --)
if (( EUID != 0 )); then unmount=(fusermount3 -u --); fi
trap 'if mountpoint -q "$scratch/before"; then "${unmount[@]}" "$scratch/before"; fi' EXIT
exec 3<work/dsu/r30/vendor.img
baseline=/proc/$$/fd/3
identity=$(python3 -B - "$baseline" <<'PY'
from pathlib import Path
import sys
from build_dsu import r30_inputs
from inspect_dsu_inputs import verify_image
_, verified, _ = r30_inputs(verify=True)
pin = verified['vendor_a']
verify_image(Path(sys.argv[1]), 'r30 vendor', pin['bytes'], pin['sha256'])
PY
)
if (( EUID == 0 )); then
    mount -t erofs -o loop,ro,nodev,nosuid,noexec "$baseline" "$scratch/before"
else
    erofsfuse "$baseline" "$scratch/before" -o ro,nodev,nosuid,noexec
fi
python3 -B -c 'import os, sys; assert os.getxattr(sys.argv[1], "security.selinux").rstrip(b"\0") == b"u:object_r:vendor_file:s0"' "$scratch/before"
tar --format=pax --numeric-owner --xattrs '--xattrs-include=*' --selinux \
    -cf "$scratch/before.tar" -C "$scratch/before" .
python3 -B - "$scratch" "$baseline" "$identity" <<'PY'
from pathlib import Path
import sys
from inspect_dsu_inputs import image_identity
from prepare_dsu_r18 import replace_tar_entry
from stage_r31_cpuset_boost import ODDO_PATH, TARGET_PATH, patch_init_oddo, patch_init_target
root, baseline = map(Path, sys.argv[1:3])
replace_tar_entry(root / 'before.tar', root / 'target.tar', TARGET_PATH, patch_init_target)
replace_tar_entry(root / 'target.tar', root / 'vendor.tar', ODDO_PATH, patch_init_oddo)
if ' '.join(map(str, image_identity(baseline.stat()))) != sys.argv[3]:
    raise ValueError('The r30 vendor image changed during staging')
PY
NAMESPACE
mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T32 --preserve-mtime --quiet \
    "$scratch/vendor.img" "$scratch/vendor.tar"
cp -- "$scratch/vendor.img" "$staging/vendor.img"
cmp -- "$scratch/vendor.img" "$staging/vendor.img"
mv -T -- "$staging/vendor.img" "$work/vendor.img"
if (( EUID == 0 )); then
    unshare --mount --propagation private bash verify_dsu_r18.sh vendor r31
else
    bash verify_dsu_r18.sh vendor r31
fi
python3 -Bu build_dsu.py --cpuset-boost
