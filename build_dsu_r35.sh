#!/usr/bin/env bash
# Build r35 from the retained system TAR and verify it against the published r34.
set -euo pipefail
cd -- "$(dirname -- "$0")"
work=work/dsu/r35
archive=DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r35-dex2oat-cgroup.zip
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --dex2oat-cgroup --verify
fi
if (( EUID != 0 )); then
    command -v erofsfuse >/dev/null
    command -v fusermount3 >/dev/null
fi
mkdir -p -- "$work"
exec 9>>"$work/build.lock"
flock -n 9
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --dex2oat-cgroup --verify
fi
scratch=$(mktemp -d -- /var/tmp/marble-r35.XXXXXXXX)
stage=
trap 'rm -rf -- "$scratch"; if [[ -n $stage ]]; then rm -rf -- "$stage"; fi' EXIT
stage=$(mktemp -d -- "$work/.system.XXXXXXXX")
python3 -B - "$scratch/system.tar" "${MARBLE_R34_SYSTEM_TAR:-}" <<'PY'
from pathlib import Path
import sys
from prepare_dsu_r18 import AGP_PATH, WORK, replace_tar_entries
from stage_r25_panel_limit import patch_panel_limit
from stage_r34_virtual_keyboard import INIT_PATH, patch_init
from stage_r35_dex2oat import PROFILE_PATH, patch_profiles

output, r34_tar = sys.argv[1:]
transforms = {PROFILE_PATH: patch_profiles}
if r34_tar:
    source = Path(r34_tar)
else:
    source = WORK / 'r20/system.tar'
    transforms.update({AGP_PATH: patch_panel_limit, INIT_PATH: patch_init})
replace_tar_entries(source, Path(output), transforms)
PY
mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet \
    "$scratch/system.img" "$scratch/system.tar"
cp -- "${MARBLE_R34_SYSTEM_IMAGE:-work/dsu/r34/system.img}" "$scratch/baseline.img"
if (( EUID == 0 )); then
    unshare --mount --propagation private bash verify_dsu_r18.sh system r35 "$scratch/baseline.img" "$scratch/system.img"
else
    bash verify_dsu_r18.sh system r35 "$scratch/baseline.img" "$scratch/system.img"
fi
fsck.erofs --extract "$scratch/system.img"
cp -- "$scratch/system.img" "$stage/system.img"
mv -T -- "$stage/system.img" "$work/system.img"
python3 -Bu build_dsu.py --dex2oat-cgroup
