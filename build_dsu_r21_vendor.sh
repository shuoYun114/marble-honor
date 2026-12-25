#!/usr/bin/env bash
# Rebuild a supported vendor image from its verified predecessor.
set -euo pipefail
cd -- "$(dirname -- "$0")"
release=r21
case ${1-} in
    r22|r27) release=$1; shift ;;
esac
if [[ $# -gt 1 || ( $# -eq 1 && $1 != --check-rebuild ) ]]; then
    printf 'Usage: bash %s [r22|r27] [--check-rebuild]\n' "$0" >&2
    exit 2
fi
if (( EUID != 0 )); then
    printf 'Run as root in WSL to mount the images read-only.\n' >&2
    exit 1
fi
work=work/dsu/$release
mkdir -p -- "$work"
exec 9>>"$work/build.lock"
flock -n 9
image=$work/vendor.img
if [[ $# -eq 0 && ( -e $image || -L $image ) ]]; then
    exec unshare --mount --propagation private bash verify_dsu_r18.sh vendor "$release"
fi
scratch=$(mktemp -d -- /var/tmp/marble-r21.XXXXXXXX)
trap 'rm -rf -- "$scratch"' EXIT
unshare --mount --propagation private bash -s -- "$scratch" "$release" <<'NAMESPACE'
set -euo pipefail
scratch=$1
release=$2
mkdir -- "$scratch"/{before,after}
cleanup() {
    for dir in after before; do
        if mountpoint -q "$scratch/$dir"; then umount -- "$scratch/$dir"; fi
    done
}
trap cleanup EXIT
previous=r16
case $release in
    r22) previous=r21 ;;
    r27) previous=r22 ;;
esac
exec 3<"work/dsu/$previous/vendor.img"
baseline=/proc/$$/fd/3
identity=$(python3 -B - "$baseline" "$previous" <<'PY'
from pathlib import Path
import sys
from build_dsu import r17_inputs, r21_inputs, r22_inputs
from inspect_dsu_inputs import verify_image
path, previous = sys.argv[1:]
inputs = {'r16': r17_inputs, 'r21': r21_inputs, 'r22': r22_inputs}[previous]
_, verified, _ = inputs(verify=True)
pin = verified['vendor_a']
verify_image(Path(path), f'{previous} vendor', pin['bytes'], pin['sha256'])
PY
)
opts=loop,ro,nodev,nosuid,noexec
mount -t erofs -o "$opts" "$baseline" "$scratch/before"
tar --format=pax --numeric-owner --xattrs '--xattrs-include=*' --selinux \
    -cf "$scratch/original.tar" -C "$scratch/before" .
python3 -B - "$scratch" "$baseline" "$identity" "$release" <<'PY'
from pathlib import Path
import sys
from inspect_dsu_inputs import image_identity
from prepare_dsu_r18 import replace_tar_entry
scratch, baseline, identity, release = sys.argv[1:]
if release == 'r21':
    from stage_r21_dolby import patch_audio_effects as transform
    path = 'etc/audio/sku_ukee/audio_effects.xml'
elif release == 'r27':
    from stage_r27_camera_memcg import INIT_PATH as path, patch_init as transform
else:
    from stage_r22_cpuset import INIT_PATH as path, patch_init as transform
root = Path(scratch)
replace_tar_entry(root / 'original.tar', root / 'vendor.tar', path, transform)
if ' '.join(map(str, image_identity(Path(baseline).stat()))) != identity:
    raise ValueError('The source vendor image changed during staging')
PY
mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T32 --preserve-mtime --quiet \
    "$scratch/vendor.img" "$scratch/vendor.tar"
mount -t erofs -o "$opts" "$scratch/vendor.img" "$scratch/after"
python3 -B - "$scratch" "$release" <<'PY'
import json
from pathlib import Path
import sys
from verify_dsu_r18 import verify_paths
root = Path(sys.argv[1])
print(json.dumps(verify_paths('vendor', root / 'before', root / 'after', sys.argv[2]), indent=2))
PY
NAMESPACE
if [[ $# -eq 1 ]]; then exit 0; fi
stage=$(mktemp -d -- "$work/.vendor.XXXXXXXX")
trap 'rm -rf -- "$scratch" "$stage"' EXIT
cp -- "$scratch/vendor.img" "$stage/vendor.img"
cmp -- "$scratch/vendor.img" "$stage/vendor.img"
mv -T -- "$stage/vendor.img" "$image"
unshare --mount --propagation private bash verify_dsu_r18.sh vendor "$release"
