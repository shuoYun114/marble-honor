#!/usr/bin/env bash
# Build and verify the r28 A3.3 Leica JNI candidate from signed offline inputs.
set -euo pipefail
cd -- "$(dirname -- "$0")"
archive=DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r28-camera-jni.zip
if [[ -e $archive || -L $archive ]]; then
    exec python3 -B build_dsu.py --camera-jni --verify
fi
if (( EUID != 0 )); then
    printf 'Run as root in WSL for read-only EROFS mounting.\n' >&2
    exit 1
fi
work=work/dsu/r28
mkdir -p -- "$work"
exec 9>>"$work/build.lock"
flock -n 9
if [[ -e $archive || -L $archive ]]; then
    exec python3 -B build_dsu.py --camera-jni --verify
fi
python3 -B -m unittest discover 2>&1 | tee "$work/tests.log"
scratch=$(mktemp -d -- /var/tmp/marble-r28.XXXXXXXX)
stage_dir=
trap 'rm -rf -- "$scratch"; if [[ -n $stage_dir ]]; then rm -rf -- "$stage_dir"; fi' EXIT
unshare --mount --propagation private bash -s -- "$scratch" <<'NAMESPACE'
set -euo pipefail
scratch=$1
mkdir -- "$scratch/before"
trap 'if mountpoint -q "$scratch/before"; then umount "$scratch/before"; fi' EXIT
exec 3<work/dsu/r24/system_ext.img
baseline=/proc/$$/fd/3
python3 -B - "$baseline" <<'PY'
from pathlib import Path
import sys
from build_dsu import r27_inputs
from inspect_dsu_inputs import verify_image
_, verified, _ = r27_inputs(verify=True)
pin = verified['system_ext_a']
verify_image(Path(sys.argv[1]), 'r27 system_ext', pin['bytes'], pin['sha256'])
PY
mount -t erofs -o loop,ro,nodev,nosuid,noexec "$baseline" "$scratch/before"
tar --format=pax --numeric-owner --xattrs '--xattrs-include=*' --selinux \
    -cf "$scratch/before.tar" -C "$scratch/before" .
python3 -B - "$scratch" <<'PY'
from pathlib import Path
import sys
from stage_r28_camera_jni import stage
root = Path(sys.argv[1])
stage(root / 'before.tar', root / 'system_ext.tar')
PY
NAMESPACE
python3 -B - "$scratch" <<'PY'
from pathlib import Path
import sys
from prepare_dsu_r18 import ABOUT_PATH, WORK, about_apk, replace_tar_entry
about = about_apk('r28')
replace_tar_entry(WORK / 'r27/product.tar', Path(sys.argv[1]) / 'product.tar', ABOUT_PATH, lambda _old: about)
PY
stage_dir=$(mktemp -d -- "$work/.images.XXXXXXXX")
for partition in system_ext product; do
    mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet "$scratch/$partition.img" "$scratch/$partition.tar"
    cp -- "$scratch/$partition.img" "$stage_dir/$partition.img"
    cmp -- "$scratch/$partition.img" "$stage_dir/$partition.img"
    mv -T -- "$stage_dir/$partition.img" "$work/$partition.img"
    unshare --mount --propagation private bash verify_dsu_r18.sh "$partition" r28
done
cp -- "$scratch/product.tar" "$stage_dir/product.tar"
mv -T -- "$stage_dir/product.tar" "$work/product.tar"
python3 -Bu build_dsu.py --camera-jni
