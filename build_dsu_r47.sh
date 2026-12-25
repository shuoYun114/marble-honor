#!/usr/bin/env bash
# 只接受 r47-window 的固定预检结果；复用挂载结果必须重新核对基线、报告和镜像。
set -euo pipefail
cd -- "$(dirname -- "$0")"
if (( EUID == 0 || $# != 0 )); then
    printf '用法：普通用户执行 bash build_dsu_r47.sh\n' >&2
    exit 2
fi
python3 -B -m unittest discover -q
work=work/dsu/r47-window-trial
if [[ ! -e $work && ! -L $work ]]; then
    scratch=$(mktemp -d /var/tmp/marble-r47-build.XXXXXXXX)
    trap 'rm -rf -- "$scratch"' EXIT
    cp -- work/dsu/r46-compat-trial/system.img "$scratch/baseline.img"
    cp -- work/dsu/r47-window-preflight/system.img "$scratch/system.img"
    python3 -B -c 'from pathlib import Path; import sys; from preflight_r47 import verify_candidate; verify_candidate(Path(sys.argv[1]))' "$scratch/system.img"
    fsck.erofs --extract "$scratch/system.img"
    bash verify_dsu_r18.sh system r47-window "$scratch/baseline.img" "$scratch/system.img"
fi
python3 -B - <<'PY'
from build_dsu import r47_inputs
from inspect_dsu_inputs import verify_image
from preflight_r47 import check_payloads, RELEASE

images, verified, _ = r47_inputs()
pin = verified['system_a']
verify_image(images['system'], RELEASE, pin['bytes'], pin['sha256'])
check_payloads(images['system'], release=RELEASE)
PY
python3 -Bu build_dsu.py --r47-window
python3 -Bu build_dsu.py --r47-window --verify
python3 -B -c 'from preflight_r47 import check_payloads, RELEASE, WORK; check_payloads(WORK / (RELEASE + "-trial/system.img"), release=RELEASE)'
