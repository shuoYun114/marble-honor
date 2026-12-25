#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
project=$PWD
scratch=$(mktemp -d)
cleanup() {
    for p in compiler sys ext product vendor; do umount "$scratch/$p" 2>/dev/null || true; done
    rm -rf "$scratch"
}
trap cleanup EXIT
mkdir "$scratch"/{compiler,sys,ext,product,vendor}
opts=loop,ro,nosuid,nodev
mount -t erofs -o "$opts" work/slim/system.img "$scratch/compiler"
mount -t erofs -o "$opts" work/base/vendor.img "$scratch/vendor"
qemu=${QEMU_AARCH64:-/tmp/marble-qemu/usr/bin/qemu-aarch64}
compiler="$scratch/compiler/system"
version=$(cat "$scratch/vendor/etc/selinux/plat_sepolicy_vers.txt")
if [[ $# == 0 ]]; then set -- mixed base; fi
for combination in "$@"; do
    compile_flags=()
    case "$combination" in
        base)
            system=work/base/system.img
            ext=work/base/system_ext.img
            product=work/base/product.img
            ;;
        mixed)
            system=work/slim/system.img
            ext=candidate/system_ext.img
            product=work/honor/product.img
            ;;
        bridge-boot)
            system=work/slim/system.img
            ext=work/slim/bridge/system_ext.img
            product=work/honor/product.img
            compile_flags=(-G -N)
            ;;
        base-companions)
            system=work/slim/system.img
            ext=work/base/system_ext.img
            product=work/base/product.img
            ;;
        *) printf 'Unknown policy input set: %s\n' "$combination" >&2; exit 2 ;;
    esac
    mount -t erofs -o "$opts" "$system" "$scratch/sys"
    mount -t erofs -o "$opts" "$ext" "$scratch/ext"
    mount -t erofs -o "$opts" "$product" "$scratch/product"
    system_policy="$scratch/sys/system/etc/selinux"
    ext_policy="$scratch/ext/etc/selinux"
    product_policy="$scratch/product/etc/selinux"
    vendor_policy="$scratch/vendor/etc/selinux"
    inputs=("$system_policy/plat_sepolicy.cil" "$system_policy/mapping/$version.cil"
            "$system_policy/mapping/$version.compat.cil" "$ext_policy/system_ext_sepolicy.cil"
            "$ext_policy/mapping/$version.cil" "$ext_policy/mapping/$version.compat.cil"
            "$product_policy/product_sepolicy.cil" "$product_policy/mapping/$version.cil"
            "$vendor_policy/plat_pub_versioned.cil" "$vendor_policy/vendor_sepolicy.cil")
    for input in "${inputs[@]}"; do test -f "$input"; done
    set +e
    "$qemu" -E "LD_LIBRARY_PATH=$compiler/lib64/bootstrap:$compiler/lib64" "$compiler/bin/bootstrap/linker64" "$compiler/bin/secilc" -m -M true -c 30 "${compile_flags[@]}" -o "$scratch/policy" -f "$scratch/contexts" "${inputs[@]}" > "$project/policy-bridge/android-$combination.log" 2>&1
    code=$?
    set -e
    printf 'exit=%s\n' "$code" >> "$project/policy-bridge/android-$combination.log"
    if [[ $code == 0 && -f $scratch/policy ]]; then
        stat -c 'compiled_policy_bytes=%s' "$scratch/policy" >> "$project/policy-bridge/android-$combination.log"
        sha256sum "$scratch/policy" | cut -d' ' -f1 >> "$project/policy-bridge/android-$combination.log"
    fi
    if [[ $combination == bridge-boot && $code != 0 ]]; then
        cat "$project/policy-bridge/android-$combination.log"
        exit "$code"
    fi
    sed -n '1,22p' "$project/policy-bridge/android-$combination.log"
    umount "$scratch/product" "$scratch/ext" "$scratch/sys"
done
