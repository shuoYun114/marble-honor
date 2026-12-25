#!/usr/bin/env bash
# Build and verify the r26 product with the signed pairing and About APKs.
set -euo pipefail
cd -- "$(dirname -- "$0")"
archive=DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r26-pairing-discovery.zip
if [[ -e $archive || -L $archive ]]; then
    exec python3 -B build_dsu.py --pairing-discovery --verify
fi
if (( EUID != 0 )); then
    printf 'Run as root in WSL for read-only EROFS mounting.\n' >&2
    exit 1
fi
work=work/dsu/r26
mkdir -p -- "$work"
exec 9>>"$work/build.lock"
flock -n 9
if [[ -e $archive || -L $archive ]]; then
    exec python3 -B build_dsu.py --pairing-discovery --verify
fi
python3 -B -m unittest discover 2>&1 | tee "$work/tests.log"
python3 -B stage_r26_pairing.py
scratch=$(mktemp -d -- /var/tmp/marble-r26-product.XXXXXXXX)
stage=
trap 'rm -rf -- "$scratch"; if [[ -n $stage ]]; then rm -rf -- "$stage"; fi' EXIT
stage=$(mktemp -d -- "$work/.product.XXXXXXXX")
cp -- "$work/product.tar" "$scratch/input.tar"
mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet "$scratch/product.img" "$scratch/input.tar"
cp -- "$scratch/product.img" "$stage/product.img"
cmp -- "$scratch/product.img" "$stage/product.img"
mv -T -- "$stage/product.img" "$work/product.img"
unshare --mount --propagation private bash verify_dsu_r18.sh product r26
python3 -Bu build_dsu.py --pairing-discovery
