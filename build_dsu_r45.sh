#!/usr/bin/env bash
# 构建并全量回读校验 r45（红外、近场通信、界面密度、双传感器、通用人工智能引擎与关于本机）。
set -euo pipefail
cd -- "$(dirname -- "$0")"

export PATH="/var/tmp/marble-offline-tools.2K5e33Re/fuse/usr/bin:/var/tmp/marble-tools.V6xNeAOj/usr/bin:$PATH"
export LD_LIBRARY_PATH="/var/tmp/marble-tools.V6xNeAOj/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

work=work/dsu/r45
staging=$work/.staging
mkdir -p -- "$staging"

scratch=$(mktemp -d /var/tmp/marble-r45-build.XXXXXXXX)
trap 'rm -rf -- "$scratch"' EXIT

echo "=== [1/5] 运行全量 Python 回归单元测试 ==="
python3 -B -m unittest discover -q

# --- 供应商分区（挂载 r44 基线并应用 r45 补丁） ---
if [[ ! -f $work/vendor-verification.json ]]; then
    echo "=== [2/5] 构建并回读校验 r45 vendor.img ==="
    mkdir -p -- "$scratch/vendor"
    cp -- work/dsu/r44/vendor.img "$scratch/vendor/baseline.img"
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
from stage_r45_vendor import stage_vendor

root = Path(sys.argv[1])
stage_vendor(root / 'before.tar', root / 'vendor.tar')
PY
VENDOR_STAGE
    mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T32 --preserve-mtime --quiet \
        "$scratch/vendor/vendor.img" "$scratch/vendor/vendor.tar"
    rm -f -- "$scratch/vendor/before.tar" "$scratch/vendor/vendor.tar"
    fsck.erofs --extract "$scratch/vendor/vendor.img"
    if (( EUID == 0 )); then
        unshare --mount --propagation private bash verify_dsu_r18.sh vendor r45 "$scratch/vendor/baseline.img" "$scratch/vendor/vendor.img"
    else
        bash verify_dsu_r18.sh vendor r45 "$scratch/vendor/baseline.img" "$scratch/vendor/vendor.img"
    fi
    cp -- "$scratch/vendor/vendor.img" "$staging/vendor.img"
    mv -T -- "$staging/vendor.img" "$work/vendor.img"
    rm -rf -- "$scratch/vendor"
fi

# --- 产品分区（生成 r45 镜像并对照 r44 基线回读） ---
if [[ ! -f $work/product-verification.json ]]; then
    echo "=== [3/5] 构建并回读校验 r45 product.img ==="
    mkdir -p -- "$scratch/product"
    python3 -B -c 'from pathlib import Path; import sys; from stage_r45_product import stage_product; stage_product(Path(sys.argv[1]))' \
        "$scratch/product/product.tar"
    mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet \
        "$scratch/product/product.img" "$scratch/product/product.tar"
    rm -f -- "$scratch/product/product.tar"
    fsck.erofs --extract "$scratch/product/product.img"
    cp -- work/dsu/r44/product.img "$scratch/product/baseline.img"
    if (( EUID == 0 )); then
        unshare --mount --propagation private bash verify_dsu_r18.sh product r45 "$scratch/product/baseline.img" "$scratch/product/product.img"
    else
        bash verify_dsu_r18.sh product r45 "$scratch/product/baseline.img" "$scratch/product/product.img"
    fi
    cp -- "$scratch/product/product.img" "$staging/product.img"
    mv -T -- "$staging/product.img" "$work/product.img"
    rm -rf -- "$scratch/product"
fi

# --- 系统分区（从 r20 完整重放至 r43，叠加 r44 与 r45 补丁并对照 r44 基线回读） ---
if [[ ! -f $work/system-verification.json ]]; then
    echo "=== [4/5] 构建并回读校验 r45 system.img ==="
    mkdir -p -- "$scratch/system"
    sys_cmd=(bash -s -- "$scratch/system")
    if (( EUID == 0 )); then
        sys_cmd=(unshare --mount --propagation private "${sys_cmd[@]}")
    fi
    "${sys_cmd[@]}" <<'SYSTEM_STAGE'
set -euo pipefail
dir=$1
mkdir -- "$dir/honor_ph"
unmount=(umount --)
if (( EUID == 0 )); then
    mount -t erofs -o loop,ro,nodev,nosuid,noexec work/honor/product_h.img "$dir/honor_ph"
else
    unmount=(fusermount3 -u --)
    erofsfuse work/honor/product_h.img "$dir/honor_ph" -o ro,nodev,nosuid,noexec
fi
trap '"${unmount[@]}" "$dir/honor_ph"' EXIT
python3 -B - "$dir" <<'PY'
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
    REFRESH_RC_PATH, REFRESH_SCRIPT_PATH, SHADOW_HWT_PATH,
    _add_tar_entry, extract_default_theme_icons,
    patch_agp_light_limit, patch_product_h_density,
)
from stage_r41_system import (
    DEFAULT_DESC_PATH, REFRESH_SYNC_RC_R41,
    extract_default_theme_description, patch_local_prop_r41,
)
from stage_r42_system import patch_local_prop_r42
from stage_r43_system import HONOR_NFC_PERM_PATH, HONOR_NFC_PERM_XML, REFRESH_SYNC_SCRIPT_R43
from stage_r44_system import HW_INIT_RC_PATH, patch_hw_init_rc_r44, patch_local_prop_r44
from stage_r45_system import (
    DUAL_SENSOR_PATH, append_relocated_ai_engines_to_tar,
    patch_dual_sensor_r45, patch_local_prop_r45, patch_refresh_sync_r45,
)

root = Path(sys.argv[1])
output = root / 'system.tar'
hwt_res = subprocess.run(
    ['dump.erofs', '--cat', f'--path=/{SHADOW_HWT_PATH}', 'work/dsu/r43/system.img'],
    capture_output=True, check=True,
)
default_icons = extract_default_theme_icons(hwt_res.stdout)
default_desc = extract_default_theme_description(hwt_res.stdout)

transforms = {
    AGP_PATH: lambda cfg: patch_agp_light_limit(
        patch_smooth_switch(patch_game_fps(patch_panel_limit(cfg)))
    ),
    INIT_PATH: patch_init,
    HW_INIT_RC_PATH: patch_hw_init_rc_r44,
    PROFILE_PATH: patch_profiles,
    LOCAL_PROP_PATH: lambda prop: patch_local_prop_r45(patch_local_prop_r44(
        patch_local_prop_r42(patch_local_prop_r41(patch_product_h_density(prop)))
    )),
    DUAL_SENSOR_PATH: patch_dual_sensor_r45,
}

with TemporaryDirectory(dir=output.parent) as tmp:
    staged = Path(tmp) / 'staged.tar'
    replace_tar_entries(WORK / 'r20/system.tar', staged, transforms)
    with tarfile.open(staged, 'a', format=tarfile.PAX_FORMAT) as archive:
        _add_tar_entry(archive, DEFAULT_THEME_DIR, None, 0o755, 0)
        _add_tar_entry(archive, DEFAULT_ICONS_PATH, default_icons, 0o644, 0)
        _add_tar_entry(archive, DEFAULT_DESC_PATH, default_desc, 0o644, 0)
        # 沿用 r44 的追加方式，写入前对 r43 刷新脚本应用 r45 补丁。
        _add_tar_entry(
            archive, REFRESH_SCRIPT_PATH, patch_refresh_sync_r45(REFRESH_SYNC_SCRIPT_R43), 0o755, 2000,
        )
        _add_tar_entry(archive, REFRESH_RC_PATH, REFRESH_SYNC_RC_R41, 0o644, 0)
        _add_tar_entry(archive, HONOR_NFC_PERM_PATH, HONOR_NFC_PERM_XML, 0o644, 0)
        append_relocated_ai_engines_to_tar(archive, root / 'honor_ph')
    staged.replace(output)
PY
SYSTEM_STAGE
    mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet \
        "$scratch/system/system.img" "$scratch/system/system.tar"
    rm -f -- "$scratch/system/system.tar"
    fsck.erofs --extract "$scratch/system/system.img"
    cp -- work/dsu/r44/system.img "$scratch/system/baseline.img"
    if (( EUID == 0 )); then
        unshare --mount --propagation private bash verify_dsu_r18.sh system r45 "$scratch/system/baseline.img" "$scratch/system/system.img"
    else
        bash verify_dsu_r18.sh system r45 "$scratch/system/baseline.img" "$scratch/system/system.img"
    fi
    cp -- "$scratch/system/system.img" "$staging/system.img"
    mv -T -- "$staging/system.img" "$work/system.img"
    rm -rf -- "$scratch/system"
fi

echo "=== [5/5] 打包并五分区流式校验 r45 整包 ==="
python3 -Bu build_dsu.py --lirc-nfc-dpi-glass-ai-about
