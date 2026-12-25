#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if (( EUID == 0 || $# != 0 )); then
    printf '请以普通用户执行 bash build_dsu_r48.sh\n' >&2
    exit 2
fi
python3 -B -m unittest discover -q
work=work/dsu/r48-blur-trial
if [[ ! -e $work && ! -L $work ]]; then
    scratch=$(mktemp -d /var/tmp/marble-r48-build.XXXXXXXX)
    trap 'rm -rf -- "$scratch"' EXIT
    cp -- work/dsu/r47-window-trial/system.img "$scratch/baseline.img"
    cp -- work/dsu/r48-blur-preflight/system.img "$scratch/system.img"
    python3 -B -c 'from pathlib import Path; import sys; from preflight_r48 import verify_candidate; verify_candidate(Path(sys.argv[1]))' "$scratch/system.img"
    fsck.erofs --extract "$scratch/system.img"
    bash verify_dsu_r18.sh system r48-blur "$scratch/baseline.img" "$scratch/system.img"
fi
python3 -B - <<'PY'
from build_dsu import r48_inputs
from inspect_dsu_inputs import verify_image
from preflight_r48 import RELEASE, SIZE, DIGEST, check_payloads
image = r48_inputs()[0]['system']
verify_image(image, RELEASE, SIZE, DIGEST)
check_payloads(image)
PY
python3 -Bu build_dsu.py --r48-blur
python3 -Bu build_dsu.py --r48-blur --verify
python3 -B -c 'from preflight_r48 import check_payloads, RELEASE, WORK; check_payloads(WORK / (RELEASE + "-trial/system.img"))'
