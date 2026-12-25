#!/usr/bin/env bash
# Build r37 and verify the resulting AGP XML against the published r36 system.
set -euo pipefail
cd -- "$(dirname -- "$0")"
work=work/dsu/r37
archive=DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r37-agp-smooth-switch.zip
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --agp-smooth-switch --verify
fi
if (( EUID != 0 )); then
    command -v erofsfuse >/dev/null
    command -v fusermount3 >/dev/null
fi
mkdir -p -- "$work"
exec 9>>"$work/build.lock"
flock -n 9
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --agp-smooth-switch --verify
fi
scratch=$(mktemp -d -- /var/tmp/marble-r37.XXXXXXXX)
stage=
trap 'rm -rf -- "$scratch"; if [[ -n $stage ]]; then rm -rf -- "$stage"; fi' EXIT
stage=$(mktemp -d -- "$work/.system.XXXXXXXX")
python3 -B - "$scratch/system.tar" "${MARBLE_R36_SYSTEM_TAR:-}" <<'PY'
from pathlib import Path
import sys
from prepare_dsu_r18 import AGP_PATH, WORK, replace_tar_entries
from stage_r25_panel_limit import patch_panel_limit
from stage_r34_virtual_keyboard import INIT_PATH, patch_init
from stage_r35_dex2oat import PROFILE_PATH, patch_profiles
from stage_r36_agp_game_fps import patch_game_fps
from stage_r37_agp_smooth_switch import patch_smooth_switch

output, r36_tar = sys.argv[1:]
if r36_tar:
    source = Path(r36_tar)
    transforms = {AGP_PATH: patch_smooth_switch}
else:
    source = WORK / 'r20/system.tar'
    transforms = {
        AGP_PATH: lambda config: patch_smooth_switch(patch_game_fps(patch_panel_limit(config))),
        INIT_PATH: patch_init,
        PROFILE_PATH: patch_profiles,
    }
replace_tar_entries(source, Path(output), transforms)
PY
mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet \
    "$scratch/system.img" "$scratch/system.tar"
cp -- "${MARBLE_R36_SYSTEM_IMAGE:-work/dsu/r36/system.img}" "$scratch/baseline.img"
if (( EUID == 0 )); then
    unshare --mount --propagation private bash verify_dsu_r18.sh system r37 "$scratch/baseline.img" "$scratch/system.img"
else
    bash verify_dsu_r18.sh system r37 "$scratch/baseline.img" "$scratch/system.img"
fi
fsck.erofs --extract "$scratch/system.img"
cp -- "$scratch/system.img" "$stage/system.img"
mv -T -- "$stage/system.img" "$work/system.img"
python3 -Bu build_dsu.py --agp-smooth-switch
