#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
work=work/dsu/r39
archive=DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r39-camera-4k.zip
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --camera-4k --verify
fi
mkdir -p -- "$work"
exec 9>>"$work/build.lock"
flock -n 9
if [[ -e $archive || -L $archive ]]; then
    exec python3 -Bu build_dsu.py --camera-4k --verify
fi
scratch=$(mktemp -d -- /var/tmp/marble-r39.XXXXXXXX)
stage=$(mktemp -d -- "$work/.odm.XXXXXXXX")
trap 'rm -rf -- "$scratch" "$stage"' EXIT
cp -- work/base/odm.img "$scratch/baseline.img"
scratch_cmd=(bash -s -- "$scratch")
if (( EUID == 0 )); then
    scratch_cmd=(unshare --mount --propagation private "${scratch_cmd[@]}")
fi
"${scratch_cmd[@]}" <<'STAGE'
set -euo pipefail
scratch=$1
mkdir -- "$scratch/before"
unmount=(umount --)
if (( EUID == 0 )); then
    mount -t erofs -o loop,ro,nodev,nosuid,noexec "$scratch/baseline.img" "$scratch/before"
else
    unmount=(fusermount3 -u --)
    erofsfuse "$scratch/baseline.img" "$scratch/before" -o ro,nodev,nosuid,noexec
fi
trap '"${unmount[@]}" "$scratch/before"' EXIT
python3 -B - "$scratch/before/etc/media_profiles_V1_0.xml" <<'PY'
import os
import sys

if not os.getxattr(sys.argv[1], 'security.selinux'):
    raise ValueError('ODM media profiles SELinux label unavailable')
PY
tar --format=pax --numeric-owner --xattrs '--xattrs-include=*' --selinux \
    -cf "$scratch/before.tar" -C "$scratch/before" .
python3 -B - "$scratch" <<'PY'
from pathlib import Path
import sys
from prepare_dsu_r18 import replace_tar_entry
from stage_r39_camera_profiles import PROFILE_PATH, patch_profiles

scratch = Path(sys.argv[1])
replace_tar_entry(scratch / 'before.tar', scratch / 'odm.tar', PROFILE_PATH, patch_profiles)
PY
STAGE
mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T32 --preserve-mtime --quiet "$scratch/odm.img" "$scratch/odm.tar"
fsck.erofs --extract "$scratch/odm.img"
cp -- "$scratch/odm.img" "$stage/odm.img"
mv -T -- "$stage/odm.img" "$work/odm.img"
if (( EUID == 0 )); then
    unshare --mount --propagation private bash verify_dsu_r18.sh odm r39
else
    bash verify_dsu_r18.sh odm r39
fi
python3 -Bu build_dsu.py --camera-4k
