#!/usr/bin/env bash
# Rebuild the r34 system image from the retained r20 TAR and the r25 display patch.
set -euo pipefail
cd -- "$(dirname -- "$0")"
work=work/dsu/r34
archive=DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r34-keyboard-cpuset.zip
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --keyboard-cpuset --verify
fi
if (( EUID != 0 )); then
    command -v erofsfuse >/dev/null
    command -v fusermount3 >/dev/null
fi
mkdir -p -- "$work"
exec 9>>"$work/build.lock"
flock -n 9
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --keyboard-cpuset --verify
fi
scratch=$(mktemp -d -- /var/tmp/marble-r34.XXXXXXXX)
stage=
trap 'rm -rf -- "$scratch"; if [[ -n $stage ]]; then rm -rf -- "$stage"; fi' EXIT
stage=$(mktemp -d -- "$work/.system.XXXXXXXX")
python3 -B - "$scratch/system.tar" <<'PY'
from pathlib import Path
import sys
from prepare_dsu_r18 import AGP_PATH, WORK, replace_tar_entries
from stage_r25_panel_limit import patch_panel_limit
from stage_r34_virtual_keyboard import INIT_PATH, patch_init

replace_tar_entries(WORK / 'r20/system.tar', Path(sys.argv[1]),
                    {AGP_PATH: patch_panel_limit, INIT_PATH: patch_init})
PY
mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet \
    "$scratch/system.img" "$scratch/system.tar"
cp -- work/dsu/r25/system.img "$scratch/baseline.img"
if (( EUID == 0 )); then
    unshare --mount --propagation private bash verify_dsu_r18.sh system r34 "$scratch/baseline.img" "$scratch/system.img"
else
    bash verify_dsu_r18.sh system r34 "$scratch/baseline.img" "$scratch/system.img"
fi
fsck.erofs --extract "$scratch/system.img"
cp -- "$scratch/system.img" "$stage/system.img"
mv -T -- "$stage/system.img" "$work/system.img"
# Packager compares each archived partition with its verified size and SHA-256.
python3 -Bu build_dsu.py --keyboard-cpuset
