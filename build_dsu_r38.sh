#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
work=work/dsu/r38
archive=DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r38-dpi-icon-mask.zip
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --dpi-icon-mask --verify
fi
mkdir -p -- "$work"
exec 9>>"$work/build.lock"
flock -n 9
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --dpi-icon-mask --verify
fi
scratch=$(mktemp -d -- /var/tmp/marble-r38.XXXXXXXX)
stage=
trap 'rm -rf -- "$scratch"; if [[ -n $stage ]]; then rm -rf -- "$stage"; fi' EXIT
stage=$(mktemp -d -- "$work/.product.XXXXXXXX")
python3 -B - "$scratch/product.tar" <<'PY'
from pathlib import Path
import sys
from stage_r38_display_product import stage_product

stage_product(Path(sys.argv[1]))
PY
mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet "$scratch/product.img" "$scratch/product.tar"
fsck.erofs --extract "$scratch/product.img"
cp -- "$scratch/product.img" "$stage/product.img"
mv -T -- "$stage/product.img" "$work/product.img"
if (( EUID == 0 )); then
    unshare --mount --propagation private bash verify_dsu_r18.sh product r38
else
    bash verify_dsu_r18.sh product r38
fi
python3 -Bu build_dsu.py --dpi-icon-mask
