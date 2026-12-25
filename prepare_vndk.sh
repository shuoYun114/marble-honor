#!/usr/bin/env bash
# Run inside WSL as root in a private mount namespace. Only regular image files are mounted.
set -euo pipefail
project=$(cd "$(dirname "$0")" && pwd)
cd "$project"
mkdir -p work/bridge
scratch=$(mktemp -d)
mkdir "$scratch/honor" "$scratch/base"
cleanup() {
    umount "$scratch/base" 2>/dev/null || true
    umount "$scratch/honor" 2>/dev/null || true
    rmdir "$scratch/base" "$scratch/honor" "$scratch"
}
trap cleanup EXIT
opts=loop,ro,nosuid,nodev,noexec
mount -t erofs -o "$opts" work/honor/system_ext.img "$scratch/honor"
mount -t erofs -o "$opts" work/base/system_ext.img "$scratch/base"
entry=apex/com.android.vndk.v32.apex
[[ -f "$scratch/base/$entry" && ! -e "$scratch/honor/$entry" ]]
taropts=(--format=pax --numeric-owner --xattrs '--xattrs-include=*' --selinux)
tar "${taropts[@]}" -cf work/bridge/system_ext.tar.partial -C "$scratch/honor" . -C "$scratch/base" "$entry"
sha256sum "$scratch/base/$entry" | cut -d' ' -f1 > work/bridge/vndk32.sha256
mv work/bridge/system_ext.tar.partial work/bridge/system_ext.tar
