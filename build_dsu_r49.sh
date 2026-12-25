#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if (( EUID == 0 || $# != 0 )); then
    printf '请以普通用户执行 bash build_dsu_r49.sh\n' >&2
    exit 2
fi
python3 -B -m unittest discover -q
work=work/dsu/r49-sim-trial
if [[ ! -e $work && ! -L $work ]]; then
    scratch=$(mktemp -d /var/tmp/marble-r49-build.XXXXXXXX)
    trap 'rm -rf -- "$scratch"' EXIT
    cp -- work/dsu/r48-blur-trial/system.img "$scratch/baseline.img"
    cp -- work/dsu/r49-sim-preflight/system.img "$scratch/system.img"
    python3 -B -c 'from pathlib import Path; import sys; from preflight_r49 import verify_candidate; verify_candidate(Path(sys.argv[1]))' "$scratch/system.img"
    fsck.erofs --extract "$scratch/system.img"
    bash verify_dsu_r18.sh system r49-sim "$scratch/baseline.img" "$scratch/system.img"
else
    [[ -d $work && ! -L $work && -f $work/system.img && ! -L $work/system.img ]]
    fsck.erofs --extract "$work/system.img"
    bash verify_dsu_r18.sh system r49-sim work/dsu/r48-blur-trial/system.img "$work/system.img"
fi
python3 -Bu - <<'PY'
from build_dsu import ROOT, build_or_verify, r49_inputs
from inspect_dsu_inputs import verify_image
from preflight_r49 import SIM_RELEASE, SIZE, DIGEST, check_payloads
images, verified, name = r49_inputs()
image = images['system']
verify_image(image, SIM_RELEASE, SIZE, DIGEST)
check_payloads(image, release=SIM_RELEASE)
if not (ROOT / 'DSU' / name).exists():
    build_or_verify(ROOT / 'DSU', False, images, verified, name)
PY
python3 -Bu build_dsu.py --r49-sim --verify
python3 -B -c 'from preflight_r49 import check_payloads, SIM_RELEASE, WORK; check_payloads(WORK / (SIM_RELEASE + "-trial/system.img"), release=SIM_RELEASE)'
