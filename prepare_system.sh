#!/usr/bin/env bash
# Export the stock Honor root including the three extra filesystem trees into one PAX stream.
# The target fstab mounts system only here. The private mounts never touch a device.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p work/merge
root=$(mktemp -d)
cleanup() {
    umount -R "$root" 2>/dev/null || true
    rmdir "$root"
}
trap cleanup EXIT
opts=loop,ro,nosuid,nodev,noexec
mount -t erofs -o "$opts" work/honor/system.img "$root"
for partition in product_h preas cust; do
    [[ -d "$root/$partition" ]]
    [[ -z $(ls -A "$root/$partition") ]]
    mount -t erofs -o "$opts" "work/honor/$partition.img" "$root/$partition"
done
tar --format=pax --numeric-owner --xattrs '--xattrs-include=*' --selinux -cf work/merge/system.tar.partial -C "$root" .
mv work/merge/system.tar.partial work/merge/system.tar
