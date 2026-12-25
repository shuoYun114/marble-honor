#!/usr/bin/env bash
# Build r33 from r31, reusing its signed APKs.
set -euo pipefail
cd -- "$(dirname -- "$0")"
work=work/dsu/r33
archive=DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r33-agp-boot-default.zip
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --agp-boot-default --verify
fi
if (( EUID != 0 )); then
    command -v erofsfuse >/dev/null
    command -v fusermount3 >/dev/null
fi
mkdir -p -- "$work"
exec 9>>"$work/build.lock"
flock -n 9
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --agp-boot-default --verify
fi
scratch=$(mktemp -d -- /var/tmp/marble-r33.XXXXXXXX)
stage=
trap 'rm -rf -- "$scratch"; if [[ -n $stage ]]; then rm -rf -- "$stage"; fi' EXIT
stage=$(mktemp -d -- "$work/.product.XXXXXXXX")
python3 -B - "$scratch/product.tar" <<'PY'
from pathlib import Path
import sys
from prepare_dsu_r18 import WORK, replace_tar_entry
from stage_r33_agp_default import PROP_PATH, patch_prop

replace_tar_entry(WORK / 'r29/product.tar', Path(sys.argv[1]), PROP_PATH, patch_prop)
PY
mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet \
    "$scratch/product.img" "$scratch/product.tar"
cp -- "$scratch/product.img" "$stage/product.img"
cmp -- "$scratch/product.img" "$stage/product.img"
mv -T -- "$stage/product.img" "$work/product.img"
if (( EUID == 0 )); then
    unshare --mount --propagation private bash verify_dsu_r18.sh product r33
else
    bash verify_dsu_r18.sh product r33
fi
fsck.erofs --extract "$work/product.img"
python3 -Bu build_dsu.py --agp-boot-default
