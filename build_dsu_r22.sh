#!/usr/bin/env bash
# Build the r22 product with its already signed About APK and verify the offline bundle.
set -euo pipefail
cd -- "$(dirname -- "$0")"
if (( EUID != 0 )); then
    printf 'Run as root in WSL for read-only EROFS mounting.\n' >&2
    exit 1
fi
archive=DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r22-cpuset-boot.zip
if [[ -e $archive || -L $archive ]]; then
    exec python3 -B build_dsu.py --cpuset-boot --verify
fi
bash build_dsu_r21_vendor.sh r22
work=work/dsu/r22
exec 9>>"$work/build.lock"
flock -n 9
if [[ -e $archive || -L $archive ]]; then
    exec python3 -B build_dsu.py --cpuset-boot --verify
fi
python3 -B - <<'PY'
from prepare_dsu_r18 import ABOUT_PATH, WORK, about_apk, replace_tar_entry
about = about_apk('r22')
replace_tar_entry(WORK / 'r21/product.tar', WORK / 'r22/product.tar', ABOUT_PATH, lambda _old: about)
PY
scratch=$(mktemp -d -- /var/tmp/marble-r22-product.XXXXXXXX)
stage=
trap 'rm -rf -- "$scratch"; if [[ -n $stage ]]; then rm -rf -- "$stage"; fi' EXIT
stage=$(mktemp -d -- "$work/.product.XXXXXXXX")
cp -- "$work/product.tar" "$scratch/input.tar"
mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet "$scratch/product.img" "$scratch/input.tar"
cp -- "$scratch/product.img" "$stage/product.img"
cmp -- "$scratch/product.img" "$stage/product.img"
mv -T -- "$stage/product.img" "$work/product.img"
unshare --mount --propagation private bash verify_dsu_r18.sh product r22
python3 -Bu build_dsu.py --cpuset-boot
