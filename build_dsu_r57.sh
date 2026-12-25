#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if (( EUID == 0 || $# != 0 )); then
    printf '请以普通用户执行 bash build_dsu_r57.sh\n' >&2
    exit 2
fi
[[ -d linux-dsu && ! -L linux-dsu && ! -L linux-dsu/DSU ]]
python3 -B -m unittest discover -q
work=linux-dsu/r57-carrier-trial
image=linux-dsu/r57-carrier-preflight/system.img
if [[ -e $work || -L $work ]]; then
    [[ -d $work && ! -L $work ]]
    image=$work/system.img
fi
[[ -f $image && ! -L $image && ! -L linux-dsu/r57-carrier-preflight ]]
python3 -B -c 'from pathlib import Path; import sys; from preflight_r57 import verify_candidate; verify_candidate(Path(sys.argv[1]))' "$image"
fsck.erofs --extract "$image"
bash verify_dsu_r18.sh system r57-carrier linux-dsu/r56-touch-trial/system.img "$image"
python3 -Bu - <<'PY'
from build_dsu import ROOT, build_or_verify, r57_inputs
from inspect_dsu_inputs import verify_image
from preflight_r57 import RELEASE, SIZE, DIGEST, check_payloads
images, verified, name = r57_inputs()
image = images['system']
verify_image(image, RELEASE, SIZE, DIGEST)
check_payloads(image)
if not (ROOT / 'linux-dsu/DSU' / name).exists():
    build_or_verify(ROOT / 'linux-dsu/DSU', False, images, verified, name)
PY
python3 -Bu build_dsu.py --r57-carrier --verify
python3 -B -c 'from preflight_r57 import check_payloads, RELEASE, WORK; check_payloads(WORK / (RELEASE + "-trial/system.img"))'
