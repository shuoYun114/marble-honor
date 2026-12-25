#!/usr/bin/env bash
# 构建并全量回读校验 r42（灵动岛/状态栏挖孔对齐 + 锁屏数字键方案一 + 禁用 LHDC 软编 + 关于本机 r42）。
set -euo pipefail
cd -- "$(dirname -- "$0")"

export PATH="/var/tmp/marble-offline-tools.2K5e33Re/fuse/usr/bin:/var/tmp/marble-tools.V6xNeAOj/usr/bin:$PATH"
export LD_LIBRARY_PATH="/var/tmp/marble-tools.V6xNeAOj/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

work=work/dsu/r42
staging=$work/.staging
mkdir -p -- "$staging"

scratch=$(mktemp -d /var/tmp/marble-r42-build.XXXXXXXX)
trap 'rm -rf -- "$scratch"' EXIT

echo "=== [1/4] 运行全量 Python 回归单元测试 ==="
python3 -B -m unittest discover -q

# --- 分区 1：Product（保留 r41 375 DPI 与全部已有覆盖包，新增 About R42 + SystemUI R42，对照 r41 product.img 挂载回读） ---
if [[ ! -f $work/product-verification.json ]]; then
    echo "=== [2/4] 构建并回读校验 r42 product.img ==="
    mkdir -p -- "$scratch/product"
    python3 -B -c 'from pathlib import Path; import sys; from stage_r42_product import stage_product; stage_product(Path(sys.argv[1]))' \
        "$scratch/product/product.tar"
    mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet \
        "$scratch/product/product.img" "$scratch/product/product.tar"
    rm -f -- "$scratch/product/product.tar"
    fsck.erofs --extract "$scratch/product/product.img"
    cp -- work/dsu/r41/product.img "$scratch/product/baseline.img"
    if (( EUID == 0 )); then
        unshare --mount --propagation private bash verify_dsu_r18.sh product r42 "$scratch/product/baseline.img" "$scratch/product/product.img"
    else
        bash verify_dsu_r18.sh product r42 "$scratch/product/baseline.img" "$scratch/product/product.img"
    fi
    cp -- "$scratch/product/product.img" "$staging/product.img"
    mv -T -- "$staging/product.img" "$work/product.img"
    rm -rf -- "$scratch/product"
fi

# --- 分区 2：System（基于 r20 system.tar 完整重放至 r41 并叠加 r42，对照 r41 system.img 挂载回读） ---
if [[ ! -f $work/system-verification.json ]]; then
    echo "=== [3/4] 构建并回读校验 r42 system.img ==="
    mkdir -p -- "$scratch/system"
    python3 -B - "$scratch/system/system.tar" <<'PY'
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
    REFRESH_RC_PATH, REFRESH_SCRIPT_PATH, REFRESH_SYNC_SCRIPT,
    SHADOW_HWT_PATH, _add_tar_entry, extract_default_theme_icons,
    patch_agp_light_limit, patch_product_h_density,
)
from stage_r41_system import (
    DEFAULT_DESC_PATH, REFRESH_SYNC_RC_R41,
    extract_default_theme_description, patch_local_prop_r41,
)
from stage_r42_system import patch_local_prop_r42

output = Path(sys.argv[1])
hwt_res = subprocess.run(
    ['dump.erofs', '--cat', f'--path=/{SHADOW_HWT_PATH}', 'work/dsu/r41/system.img'],
    capture_output=True, check=True,
)
default_icons = extract_default_theme_icons(hwt_res.stdout)
default_desc = extract_default_theme_description(hwt_res.stdout)

transforms = {
    AGP_PATH: lambda cfg: patch_agp_light_limit(
        patch_smooth_switch(patch_game_fps(patch_panel_limit(cfg)))
    ),
    INIT_PATH: patch_init,
    PROFILE_PATH: patch_profiles,
    LOCAL_PROP_PATH: lambda prop: patch_local_prop_r42(
        patch_local_prop_r41(patch_product_h_density(prop))
    ),
}

with TemporaryDirectory(dir=output.parent) as tmp:
    staged = Path(tmp) / 'staged.tar'
    replace_tar_entries(WORK / 'r20/system.tar', staged, transforms)
    with tarfile.open(staged, 'a', format=tarfile.PAX_FORMAT) as archive:
        _add_tar_entry(archive, DEFAULT_THEME_DIR, None, 0o755, 0)
        _add_tar_entry(archive, DEFAULT_ICONS_PATH, default_icons, 0o644, 0)
        _add_tar_entry(archive, DEFAULT_DESC_PATH, default_desc, 0o644, 0)
        _add_tar_entry(archive, REFRESH_SCRIPT_PATH, REFRESH_SYNC_SCRIPT, 0o755, 2000)
        _add_tar_entry(archive, REFRESH_RC_PATH, REFRESH_SYNC_RC_R41, 0o644, 0)
    staged.replace(output)
PY
    mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet \
        "$scratch/system/system.img" "$scratch/system/system.tar"
    rm -f -- "$scratch/system/system.tar"
    fsck.erofs --extract "$scratch/system/system.img"
    cp -- work/dsu/r41/system.img "$scratch/system/baseline.img"
    if (( EUID == 0 )); then
        unshare --mount --propagation private bash verify_dsu_r18.sh system r42 "$scratch/system/baseline.img" "$scratch/system/system.img"
    else
        bash verify_dsu_r18.sh system r42 "$scratch/system/baseline.img" "$scratch/system/system.img"
    fi
    cp -- "$scratch/system/system.img" "$staging/system.img"
    mv -T -- "$staging/system.img" "$work/system.img"
    rm -rf -- "$scratch/system"
fi

echo "=== [4/4] 打包并五分区流式校验 r42 整包 ==="
python3 -Bu build_dsu.py --notch-bt-pin-about
