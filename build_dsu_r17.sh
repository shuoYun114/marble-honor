#!/usr/bin/env bash
# Build and verify an offline r17 bundle from the retained r15/r16 inputs.
set -euo pipefail

usage() {
    printf 'Usage: bash %s ANDROID_SDK KEYSTORE KEY_ALIAS\n       bash %s --resume\n' "$0" "$0"
    printf '\n--resume uses the retained product image and signed APKs.\n'
    printf 'It reads back both images, building system.img from system.tar if needed,\n'
    printf 'then packages r17. If the ZIP exists, it only verifies the archive.\n'
}
mode=full
if [[ $# -eq 1 && $1 == --help ]]; then
    usage
    exit 0
elif [[ $# -eq 1 && $1 == --resume ]]; then
    mode=resume
elif [[ $# -eq 3 && $1 != --* ]]; then
    sdk=$(realpath -- "$1")
    keystore=$(realpath -- "$2")
    alias=$3
else
    usage >&2
    exit 2
fi
cd -- "$(dirname -- "$0")"

require_tools() {
    local tool
    for tool in "$@"; do
        command -v "$tool" >/dev/null || { printf 'Missing tool %s\n' "$tool" >&2; exit 1; }
    done
}

require_inputs() {
    local input
    for input in "$@"; do
        [[ -f "$input" && -r "$input" ]] || { printf 'Missing readable input %s\n' "$input" >&2; exit 1; }
    done
}

require_tar_mkfs() {
    local mkfs_help
    require_tools mkfs.erofs
    mkfs_help=$(mkfs.erofs --help 2>&1 || true)
    if [[ "$mkfs_help" != *--tar* ]]; then
        printf 'mkfs.erofs must support building from a tar archive (--tar=f)\n' >&2
        exit 1
    fi
}

build_image() {
    local partition=$1
    cp --sparse=always -- "$work/$partition.tar" "$image_scratch/input.tar"
    mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --quiet \
        "$image_scratch/$partition.img" "$image_scratch/input.tar"
    cp -- "$image_scratch/$partition.img" "$scratch/$partition.img"
    mv -T -- "$scratch/$partition.img" "$work/$partition.img"
    rm -f -- "$image_scratch/input.tar" "$image_scratch/$partition.img"
}

require_tools python3 flock
python_check=$'import sys\nif sys.version_info < (3, 11):\n    sys.exit("Python 3.11 or newer is required")'
python3 -c "$python_check"

work=work/dsu/r17
mkdir -p -- "$work"
exec 9>>"$work/build.lock"
flock -n 9 || { printf 'Another r17 build is already running\n' >&2; exit 1; }
archive=DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r17-refresh-readback.zip
if [[ -e "$archive" || -L "$archive" ]]; then
    if [[ $mode == resume ]]; then
        python3 -B build_dsu.py --refresh-readback --verify
        exit 0
    fi
    printf 'Build output already exists at %s\n' "$archive" >&2
    exit 1
fi

require_tools losetup mount umount unshare
require_inputs work/dsu/r15/system.img work/dsu/r16/product.img work/dsu/r16/vendor.img \
    work/dsu/r5/system_ext.img work/base/odm.img
build_system_on_resume=false
if [[ $mode == resume ]]; then
    require_inputs "$work/product.img"
    if [[ -e "$work/system.img" || -L "$work/system.img" ]]; then
        require_inputs "$work/system.img"
    else
        require_inputs "$work/system.tar"
        require_tar_mkfs
        build_system_on_resume=true
    fi
else
    require_tools javac java dump.erofs
    require_tar_mkfs
    for tool in aapt2 zipalign; do
        [[ -x "$sdk/build-tools/36.0.0/$tool" ]] || {
            printf 'Missing Linux Android Build Tools executable %s\n' "$sdk/build-tools/36.0.0/$tool" >&2
            exit 1
        }
    done
    require_inputs "$keystore" "$sdk/platforms/android-36/android.jar" \
        "$sdk/build-tools/36.0.0/lib/d8.jar" "$sdk/build-tools/36.0.0/lib/apksigner.jar" \
        "$sdk/build-tools/36.0.0/core-lambda-stubs.jar" \
        work/dsu/r15/system.tar work/dsu/r16/product.tar work/base/system.img \
        work/dsu/r10/refresh/MarbleRefreshRate.apk work/dsu/r14/carrier/MarbleCarrierDefaults.apk \
        work/dsu/r13/pairing/MarbleBluetoothPair.apk
    : "${MARBLE_APK_STORE_PASSWORD:?Set MARBLE_APK_STORE_PASSWORD for the product APK signing key}"
fi

mount_namespace=(unshare --mount --propagation private)
if (( EUID != 0 )); then
    command -v sudo >/dev/null || { printf 'sudo is required for the EROFS readback\n' >&2; exit 1; }
    mount_namespace=(sudo "${mount_namespace[@]}")
fi
# Use the same PATH as the privileged readback. sudo may select another Python.
if ! "${mount_namespace[@]}" python3 -c "$python_check"; then
    printf 'EROFS readback requires a private mount namespace and Python 3.11+ on its PATH\n' >&2
    exit 1
fi

if [[ $mode == full || $build_system_on_resume == true ]]; then
    scratch=$(mktemp -d -- "$work/.build.XXXXXXXX")
    image_scratch=
    trap 'rm -rf -- "$scratch"; if [[ -n "$image_scratch" ]]; then rm -rf -- "$image_scratch"; fi' EXIT
    # mkfs.erofs expands large sparse files while building. DrvFS can reject those writes.
    image_scratch=$(mktemp -d -- /var/tmp/marble-erofs.XXXXXXXX)
fi

if [[ $mode == full ]]; then
    python3 -B -m unittest discover -p 'test_*.py'
    mkdir -- "$scratch/classes"
    javac -encoding UTF-8 -d "$scratch/classes" \
        refresh-rate/RefreshPolicy.java work/dsu/r10/refresh/RefreshPolicyCheck.java \
        carrier-defaults/CarrierPolicy.java carrier-defaults/tests/CarrierRadioCapabilitiesCheck.java
    java -cp "$scratch/classes" local.marble.port.refreshrate.RefreshPolicyCheck
    java -cp "$scratch/classes" local.marble.port.carrierdefaults.CarrierRadioCapabilitiesCheck

    for component in about refresh-rate carrier-defaults bluetooth-pair; do
        python3 -B build_refresh_apk.py --component "$component" --sdk "$sdk" --keystore "$keystore" --alias "$alias"
    done
    dump.erofs --path=/system/etc/apns-conf.xml --cat work/base/system.img > "$scratch/a33-apns-conf.xml"
    mv -T -- "$scratch/a33-apns-conf.xml" "$work/a33-apns-conf.xml"
    python3 -B prepare_dsu_r17_product.py
    python3 -B prepare_dsu_r17_system.py
    build_image product
    build_image system
fi
"${mount_namespace[@]}" bash verify_dsu_r17_product.sh
if [[ $build_system_on_resume == true ]]; then
    build_image system
fi
"${mount_namespace[@]}" bash verify_dsu_r17_product.sh --system
python3 -B build_dsu.py --refresh-readback
