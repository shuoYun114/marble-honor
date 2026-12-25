#!/usr/bin/env bash
# Rebuild and verify the r27 camera memory cgroup cleanup.
set -euo pipefail
cd -- "$(dirname -- "$0")"
archive=DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r27-camera-memcg.zip
if [[ -e $archive || -L $archive ]]; then
    exec python3 -B build_dsu.py --camera-memcg --verify
fi
if (( EUID != 0 )); then
    printf 'Run as root in WSL for read-only EROFS mounting.\n' >&2
    exit 1
fi
work=work/dsu/r27
mkdir -p -- "$work"
exec 9>>"$work/product-build.lock"
flock -n 9
if [[ -e $archive || -L $archive ]]; then
    exec python3 -B build_dsu.py --camera-memcg --verify
fi
python3 -B -m unittest discover 2>&1 | tee "$work/tests.log"
bash build_dsu_r21_vendor.sh r27
python3 -B - <<'PY'
from prepare_dsu_r18 import ABOUT_PATH, WORK, about_apk, replace_tar_entry
about = about_apk('r27')
replace_tar_entry(WORK / 'r26/product.tar', WORK / 'r27/product.tar', ABOUT_PATH, lambda _old: about)
PY
scratch=$(mktemp -d -- /var/tmp/marble-r27-product.XXXXXXXX)
stage=
trap 'rm -rf -- "$scratch"; if [[ -n $stage ]]; then rm -rf -- "$stage"; fi' EXIT
stage=$(mktemp -d -- "$work/.product.XXXXXXXX")
cp -- "$work/product.tar" "$scratch/input.tar"
mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet "$scratch/product.img" "$scratch/input.tar"
cp -- "$scratch/product.img" "$stage/product.img"
cmp -- "$scratch/product.img" "$stage/product.img"
mv -T -- "$stage/product.img" "$work/product.img"
unshare --mount --propagation private bash verify_dsu_r18.sh product r27
python3 -Bu build_dsu.py --camera-memcg
