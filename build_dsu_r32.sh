#!/usr/bin/env bash
# Build r32 using the signed About overlay and Honor refresh helper.
set -euo pipefail
cd -- "$(dirname -- "$0")"
work=work/dsu/r32
archive=DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r32-refresh-replay.zip
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --refresh-replay --verify
fi
if (( EUID != 0 )); then
    command -v erofsfuse >/dev/null
    command -v fusermount3 >/dev/null
fi
mkdir -p -- "$work"
exec 9>>"$work/build.lock"
flock -n 9
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --refresh-replay --verify
fi
python3 -B -m unittest discover 2>&1 | tee "$work/tests.log"
python3 -B refresh-rate-r32/test_refresh_replay.py 2>&1 | tee -a "$work/tests.log"
python3 -B stage_r32_refresh_replay.py
scratch=$(mktemp -d -- /var/tmp/marble-r32.XXXXXXXX)
stage=
trap 'rm -rf -- "$scratch"; if [[ -n $stage ]]; then rm -rf -- "$stage"; fi' EXIT
stage=$(mktemp -d -- "$work/.product.XXXXXXXX")
cp -- "$work/product.tar" "$scratch/product.tar"
mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet \
    "$scratch/product.img" "$scratch/product.tar"
cp -- "$scratch/product.img" "$stage/product.img"
cmp -- "$scratch/product.img" "$stage/product.img"
mv -T -- "$stage/product.img" "$work/product.img"
if (( EUID == 0 )); then
    unshare --mount --propagation private bash verify_dsu_r18.sh product r32
else
    bash verify_dsu_r18.sh product r32
fi
python3 -Bu build_dsu.py --refresh-replay
