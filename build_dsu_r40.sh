#!/usr/bin/env bash
# 构建并完整回读校验 r40（system + vendor + odm 三分区联动更新，基于已发布的 r39 基线）。
set -euo pipefail
cd -- "$(dirname -- "$0")"

export PATH="/var/tmp/marble-offline-tools.2K5e33Re/fuse/usr/bin:/var/tmp/marble-tools.V6xNeAOj/usr/bin:$PATH"
export LD_LIBRARY_PATH="/var/tmp/marble-tools.V6xNeAOj/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

work=work/dsu/r40
archive=DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r40-display-bt-sync.zip
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --display-bt-sync --verify
fi
if (( EUID != 0 )); then
    command -v erofsfuse >/dev/null
    command -v fusermount3 >/dev/null
fi
mkdir -p -- "$work"
exec 9>>"$work/build.lock"
flock -n 9
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --display-bt-sync --verify
fi

echo "=== [1/5] 运行全部回归单元测试 ==="
python3 -B -m unittest discover 2>&1 | tee "$work/tests.log"

scratch=$(mktemp -d -- /var/tmp/marble-r40.XXXXXXXX)
staging=$(mktemp -d -- "$work/.staging.XXXXXXXX")
trap 'rm -rf -- "$scratch" "$staging"' EXIT

# --- 分区 1：ODM（基于 r39 odm.img，放开 H.264 60 FPS 上限） ---
if [[ ! -f $work/odm-verification.json ]]; then
    echo "=== [2/5] 构建并回读校验 r40 odm.img ==="
    mkdir -p -- "$scratch/odm"
    cp -- work/dsu/r39/odm.img "$scratch/odm/baseline.img"
    odm_cmd=(bash -s -- "$scratch/odm")
    if (( EUID == 0 )); then
        odm_cmd=(unshare --mount --propagation private "${odm_cmd[@]}")
    fi
    "${odm_cmd[@]}" <<'ODM_STAGE'
set -euo pipefail
dir=$1
mkdir -- "$dir/before"
unmount=(umount --)
if (( EUID == 0 )); then
    mount -t erofs -o loop,ro,nodev,nosuid,noexec "$dir/baseline.img" "$dir/before"
else
    unmount=(fusermount3 -u --)
    erofsfuse "$dir/baseline.img" "$dir/before" -o ro,nodev,nosuid,noexec
fi
trap '"${unmount[@]}" "$dir/before"' EXIT
tar --format=pax --numeric-owner --xattrs '--xattrs-include=*' --selinux \
    -cf "$dir/before.tar" -C "$dir/before" .
python3 -B - "$dir" <<'PY'
from pathlib import Path
import sys
from prepare_dsu_r18 import replace_tar_entry
from stage_r40_odm_camera import PROFILE_PATH, patch_profiles_60fps

root = Path(sys.argv[1])
replace_tar_entry(root / 'before.tar', root / 'odm.tar', PROFILE_PATH, patch_profiles_60fps)
PY
ODM_STAGE
    mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T32 --preserve-mtime --quiet \
        "$scratch/odm/odm.img" "$scratch/odm/odm.tar"
    fsck.erofs --extract "$scratch/odm/odm.img"
    cp -- "$scratch/odm/odm.img" "$staging/odm.img"
    mv -T -- "$staging/odm.img" "$work/odm.img"
    if (( EUID == 0 )); then
        unshare --mount --propagation private bash verify_dsu_r18.sh odm r40 "$scratch/odm/baseline.img" "$scratch/odm/odm.img"
    else
        bash verify_dsu_r18.sh odm r40 "$scratch/odm/baseline.img" "$scratch/odm/odm.img"
    fi
    rm -rf -- "$scratch/odm"
fi

# --- 分区 2：Vendor（基于 r31 vendor.img，关闭 A2DP 硬件卸载并切换至标准 bluetooth 模块） ---
if [[ ! -f $work/vendor-verification.json ]]; then
    echo "=== [3/5] 构建并回读校验 r40 vendor.img ==="
    mkdir -p -- "$scratch/vendor"
    cp -- work/dsu/r31/vendor.img "$scratch/vendor/baseline.img"
    vendor_cmd=(bash -s -- "$scratch/vendor")
    if (( EUID == 0 )); then
        vendor_cmd=(unshare --mount --propagation private "${vendor_cmd[@]}")
    fi
    "${vendor_cmd[@]}" <<'VENDOR_STAGE'
set -euo pipefail
dir=$1
mkdir -- "$dir/before"
unmount=(umount --)
if (( EUID == 0 )); then
    mount -t erofs -o loop,ro,nodev,nosuid,noexec "$dir/baseline.img" "$dir/before"
else
    unmount=(fusermount3 -u --)
    erofsfuse "$dir/baseline.img" "$dir/before" -o ro,nodev,nosuid,noexec
fi
trap '"${unmount[@]}" "$dir/before"' EXIT
python3 -B -c 'import os, sys; assert os.getxattr(sys.argv[1], "security.selinux").rstrip(b"\0") == b"u:object_r:vendor_file:s0"' "$dir/before"
tar --format=pax --numeric-owner --xattrs '--xattrs-include=*' --selinux \
    -cf "$dir/before.tar" -C "$dir/before" .
python3 -B - "$dir" <<'PY'
from pathlib import Path
import sys
from prepare_dsu_r18 import replace_tar_entries
from stage_r40_vendor_bt import TRANSFORMS

root = Path(sys.argv[1])
replace_tar_entries(root / 'before.tar', root / 'vendor.tar', TRANSFORMS)
PY
VENDOR_STAGE
    mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T32 --preserve-mtime --quiet \
        "$scratch/vendor/vendor.img" "$scratch/vendor/vendor.tar"
    fsck.erofs --extract "$scratch/vendor/vendor.img"
    cp -- "$scratch/vendor/vendor.img" "$staging/vendor.img"
    mv -T -- "$staging/vendor.img" "$work/vendor.img"
    if (( EUID == 0 )); then
        unshare --mount --propagation private bash verify_dsu_r18.sh vendor r40 "$scratch/vendor/baseline.img" "$scratch/vendor/vendor.img"
    else
        bash verify_dsu_r18.sh vendor r40 "$scratch/vendor/baseline.img" "$scratch/vendor/vendor.img"
    fi
    rm -rf -- "$scratch/vendor"
fi

# --- 分区 3：System（基于 r20 system.tar 完整重放至 r37 再叠加 r40，对照 r37 system.img 挂载回读） ---
if [[ ! -f $work/system-verification.json ]]; then
    echo "=== [4/5] 构建并回读校验 r40 system.img ==="
    mkdir -p -- "$scratch/system"
    python3 -B - "$scratch/system/system.tar" <<'PY'
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

from prepare_dsu_r18 import AGP_PATH, WORK, replace_tar_entries
from stage_r25_panel_limit import patch_panel_limit
from stage_r34_virtual_keyboard import INIT_PATH, patch_init
from stage_r35_dex2oat import PROFILE_PATH, patch_profiles
from stage_r36_agp_game_fps import patch_game_fps
from stage_r37_agp_smooth_switch import patch_smooth_switch
from stage_r40_system import (
    DEFAULT_ICONS_PATH, DEFAULT_THEME_DIR, LOCAL_PROP_PATH,
    REFRESH_RC_PATH, REFRESH_SCRIPT_PATH, REFRESH_SYNC_RC, REFRESH_SYNC_SCRIPT,
    SHADOW_HWT_PATH, _add_tar_entry, extract_default_theme_icons,
    patch_agp_light_limit, patch_product_h_density,
)

output = Path(sys.argv[1])
hwt_res = subprocess.run(
    ['dump.erofs', '--cat', f'--path=/{SHADOW_HWT_PATH}', 'work/dsu/r37/system.img'],
    capture_output=True, check=True,
)
default_icons = extract_default_theme_icons(hwt_res.stdout)

transforms = {
    AGP_PATH: lambda cfg: patch_agp_light_limit(
        patch_smooth_switch(patch_game_fps(patch_panel_limit(cfg)))
    ),
    INIT_PATH: patch_init,
    PROFILE_PATH: patch_profiles,
    LOCAL_PROP_PATH: patch_product_h_density,
}

with TemporaryDirectory(dir=output.parent) as tmp:
    staged = Path(tmp) / 'staged.tar'
    replace_tar_entries(WORK / 'r20/system.tar', staged, transforms)
    with tarfile.open(staged, 'a', format=tarfile.PAX_FORMAT) as archive:
        _add_tar_entry(archive, DEFAULT_THEME_DIR, None, 0o755, 0)
        _add_tar_entry(archive, DEFAULT_ICONS_PATH, default_icons, 0o644, 0)
        _add_tar_entry(archive, REFRESH_SCRIPT_PATH, REFRESH_SYNC_SCRIPT, 0o755, 2000)
        _add_tar_entry(archive, REFRESH_RC_PATH, REFRESH_SYNC_RC, 0o644, 0)
    staged.replace(output)
PY
    mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet \
        "$scratch/system/system.img" "$scratch/system/system.tar"
    rm -f -- "$scratch/system/system.tar"
    fsck.erofs --extract "$scratch/system/system.img"
    cp -- work/dsu/r37/system.img "$scratch/system/baseline.img"
    if (( EUID == 0 )); then
        unshare --mount --propagation private bash verify_dsu_r18.sh system r40 "$scratch/system/baseline.img" "$scratch/system/system.img"
    else
        bash verify_dsu_r18.sh system r40 "$scratch/system/baseline.img" "$scratch/system/system.img"
    fi
    cp -- "$scratch/system/system.img" "$staging/system.img"
    mv -T -- "$staging/system.img" "$work/system.img"
    rm -rf -- "$scratch/system"
fi

echo "=== [5/5] 打包并五分区流式校验 r40 整包 ==="
python3 -Bu build_dsu.py --display-bt-sync
