#!/usr/bin/env bash
# r46 仅系统分区的试验构建，保留 r45 其余四分区及全部历史覆盖包。
set -euo pipefail
cd -- "$(dirname -- "$0")"
if (( $# > 2 )) || [[ $# -ge 1 && $1 != --from-preflight ]]; then
    printf '用法：bash build_dsu_r46.sh [--from-preflight [r46|r46-avatar|r46-compat]]\n' >&2
    exit 2
fi
release=${2-r46}
case "$release" in
    r46|r46-avatar|r46-compat) ;;
    *) printf '未知候选：%s\n' "$release" >&2; exit 2 ;;
esac
python3 -B -m unittest discover -q
if (( EUID != 0 )) && ! command -v erofsfuse >/dev/null; then
    [[ -r /dev/fuse && -w /dev/fuse ]] || { printf '缺少可用的 FUSE 设备。\n' >&2; exit 1; }
    pkg-config --exists fuse3 glib-2.0
    command -v cc fusermount3 dump.erofs >/dev/null
fi

work=work/dsu/$release
if [[ $release != r46 ]]; then work=$work-trial; fi
if [[ -e $work || -L $work ]]; then
    printf '已有 %s 目录，停止以免覆盖。\n' "$work" >&2
    exit 1
fi
scratch=$(mktemp -d /var/tmp/marble-r46-build.XXXXXXXX)
trap 'rm -rf -- "$scratch"' EXIT
cp -- work/dsu/r45/system.img "$scratch/baseline.img"
python3 -B - "$scratch/baseline.img" <<'PY'
from pathlib import Path
import sys
from build_dsu import r46_baseline
from inspect_dsu_inputs import verify_image

pin = r46_baseline()[1]['system_a']
verify_image(Path(sys.argv[1]), 'r45 system', pin['bytes'], pin['sha256'])
PY

namespace=()
if (( EUID == 0 )); then
    namespace=(unshare --mount --propagation private)
fi
if [[ ${1:-} == --from-preflight ]]; then
    cp -- "work/dsu/${release}-preflight/system.img" "$scratch/system.img"
    python3 -B - "$scratch/system.img" "$release" <<'PY'
from pathlib import Path
import sys
from preflight_r46 import verify_saved_candidate

verify_saved_candidate(Path(sys.argv[1]), release=sys.argv[2])
PY
else
"${namespace[@]}" bash -s -- "$scratch" <<'STAGE'
set -euo pipefail
dir=$1
mkdir -- "$dir/before"
if (( EUID == 0 )); then
    mount -t erofs -o loop,ro,nodev,nosuid,noexec "$dir/baseline.img" "$dir/before"
    trap 'umount -- "$dir/before"' EXIT
else
    if command -v erofsfuse >/dev/null; then
        erofsfuse "$dir/baseline.img" "$dir/before" -o ro,nodev,nosuid,noexec
    else
        python3 -B r46_mount.py "$dir/baseline.img" "$dir/before"
    fi
    trap 'fusermount3 -u -- "$dir/before"' EXIT
fi
python3 -B -c 'import os,sys; os.getxattr(sys.argv[1], "security.selinux")' "$dir/before/system/bin/sh"
tar --format=pax --numeric-owner --xattrs '--xattrs-include=*' --selinux \
    -cf "$dir/before.tar" -C "$dir/before" .
STAGE
python3 -B - "$scratch" <<'PY'
from pathlib import Path
import sys
from stage_r46_system import stage_system

root = Path(sys.argv[1])
stage_system(root / 'before.tar', root / 'system.tar')
PY
mkfs.erofs --tar=f -zlz4hc,9 -C4096 -T1533657660 --preserve-mtime --quiet \
    "$scratch/system.img" "$scratch/system.tar"
fi
fsck.erofs --extract "$scratch/system.img"
"${namespace[@]}" bash verify_dsu_r18.sh system "$release" "$scratch/baseline.img" "$scratch/system.img"
package=(python3 -Bu build_dsu.py --power-nfc-brightness --r46-variant "$release")
"${package[@]}"
"${package[@]}" --verify
python3 -B -c 'import sys; from pathlib import Path; from stage_r46_system import check_payloads; check_payloads(Path(sys.argv[1]), release=sys.argv[2])' "$work/system.img" "$release"
