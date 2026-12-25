#!/usr/bin/env bash
# Read back each candidate against its verified predecessor in an isolated namespace.
set -euo pipefail
cd -- "$(dirname -- "$0")"
usage() {
    printf 'Usage: bash %s {system|product} [r18|r19|r20|r25]\n       bash %s {product|vendor} {r21|r22|r27}\n       bash %s {product|system_ext} {r23|r24|r28}\n       bash %s product {r26|r29|r32|r33|r38}\n       bash %s vendor {r30|r31}\n       bash %s system {r34|r35|r36|r37} [BASELINE_COPY CANDIDATE_COPY]\n       bash %s odm r39\n' "$0" "$0" "$0" "$0" "$0" "$0" "$0" >&2
    exit 2
}
if [[ $# -lt 1 || ( $# -gt 2 && $# -ne 4 ) ]]; then usage; fi
partition=$1
release=${2:-r18}
trial=false
case "$release" in r47-window|r48-blur|r49-sim|r50-tree|r51-card|r52-daily|r53-stability|r54-display|r55-recovery|r56-touch|r57-carrier|r58-background) trial=true ;; esac
if [[ $# -eq 4 && $release != r3[4-7] && $release != r4[0-6] && $release != r46-avatar && $release != r46-compat && $trial == false ]]; then usage; fi
case "$release" in
    r18) baseline_release=r17 ;;
    r19) baseline_release=r18 ;;
    r20) baseline_release=r19 ;;
    r21) baseline_release=r20 ;;
    r22) baseline_release=r21 ;;
    r23) baseline_release=r22 ;;
    r24) baseline_release=r23 ;;
    r25) baseline_release=r24 ;;
    r26) baseline_release=r25 ;;
    r27) baseline_release=r26 ;;
    r28) baseline_release=r27 ;;
    r29) baseline_release=r28 ;;
    r30) baseline_release=r29 ;;
    r31) baseline_release=r30 ;;
    r32|r33) baseline_release=r31 ;;
    r34) baseline_release=r33 ;;
    r35) baseline_release=r34 ;;
    r36) baseline_release=r35 ;;
    r37) baseline_release=r36 ;;
    r38) baseline_release=r37 ;;
    r39) baseline_release=r38 ;;
    r40) baseline_release=r39 ;;
    r41) baseline_release=r40 ;;
    r42) baseline_release=r41 ;;
    r43) baseline_release=r42 ;;
    r44) baseline_release=r43 ;;
    r45) baseline_release=r44 ;;
    r46|r46-avatar|r46-compat) baseline_release=r45 ;;
    r47-window) baseline_release=r46-compat-trial ;;
    r48-blur) baseline_release=r47-window-trial ;;
    r49-sim) baseline_release=r48-blur-trial ;;
    r50-tree) baseline_release=r49-sim-trial ;;
    r51-card) baseline_release=r50-tree-trial ;;
    r52-daily) baseline_release=r51-card-trial ;;
    r53-stability) baseline_release=r52-daily-trial ;;
    r54-display) baseline_release=r53-stability-trial ;;
    r55-recovery) baseline_release=r54-display-trial ;;
    r56-touch) baseline_release=r55-recovery-trial ;;
    r57-carrier) baseline_release=r56-touch-trial ;;
    r58-background) baseline_release=r57-carrier-trial ;;
    *) usage ;;
esac
case "$release:$partition" in
    r18:system|r18:product|r19:system|r19:product|r20:system|r20:product|r21:product|r22:product|r22:vendor|r23:product|r24:product|r24:system_ext|r25:product|r25:system|r26:product|r27:product|r28:product|r29:product|r32:product|r33:product|r38:product) ;;
    r28:system_ext) baseline_release=r24 ;;
    r30:vendor|r31:vendor|r34:system|r35:system|r36:system|r37:system|r39:odm|r40:system|r40:vendor|r40:odm|r41:system|r41:product|r42:system|r42:product|r43:system|r43:product|r43:odm|r44:system|r44:product|r44:vendor|r45:system|r45:product|r45:vendor) ;;
    r46:system|r46-avatar:system|r46-compat:system) ;;
    r47-window:system|r48-blur:system|r49-sim:system|r50-tree:system|r51-card:system|r52-daily:system|r53-stability:system|r54-display:system|r55-recovery:system|r56-touch:system|r57-carrier:system|r58-background:system) [[ $# -eq 4 ]] || usage ;;
    r27:vendor) baseline_release=r22 ;;
    r23:system_ext) baseline_release=r5 ;;
    r21:vendor) baseline_release=r16 ;;
    *) usage ;;
esac
baseline_image="work/dsu/$baseline_release/$partition.img"
# Resolve inherited baseline partitions to their retained images.
if [[ $release:$partition == r25:system ]]; then baseline_image=work/dsu/r20/system.img; fi
if [[ $release:$partition == r34:system ]]; then baseline_image=work/dsu/r25/system.img; fi
if [[ $release:$partition == r38:product ]]; then baseline_image=work/dsu/r33/product.img; fi
if [[ $release:$partition == r39:odm ]]; then baseline_image=work/base/odm.img; fi
if [[ $release:$partition == r40:system ]]; then baseline_image=work/dsu/r37/system.img; fi
if [[ $release:$partition == r40:vendor ]]; then baseline_image=work/dsu/r31/vendor.img; fi
if [[ $release:$partition == r40:odm ]]; then baseline_image=work/dsu/r39/odm.img; fi
if [[ $release:$partition == r41:system ]]; then baseline_image=work/dsu/r40/system.img; fi
if [[ $release:$partition == r41:product ]]; then baseline_image=work/dsu/r38/product.img; fi
if [[ $release:$partition == r42:system ]]; then baseline_image=work/dsu/r41/system.img; fi
if [[ $release:$partition == r42:product ]]; then baseline_image=work/dsu/r41/product.img; fi
if [[ $release:$partition == r43:system ]]; then baseline_image=work/dsu/r42/system.img; fi
if [[ $release:$partition == r43:product ]]; then baseline_image=work/dsu/r42/product.img; fi
if [[ $release:$partition == r43:odm ]]; then baseline_image=work/dsu/r40/odm.img; fi
if [[ $release:$partition == r44:system ]]; then baseline_image=work/dsu/r43/system.img; fi
if [[ $release:$partition == r44:product ]]; then baseline_image=work/dsu/r43/product.img; fi
if [[ $release:$partition == r44:vendor ]]; then baseline_image=work/dsu/r40/vendor.img; fi
if [[ $release:$partition == r45:system ]]; then baseline_image=work/dsu/r44/system.img; fi
if [[ $release:$partition == r45:product ]]; then baseline_image=work/dsu/r44/product.img; fi
if [[ $release:$partition == r45:vendor ]]; then baseline_image=work/dsu/r44/vendor.img; fi
if [[ $release:$partition == r30:vendor ]]; then baseline_image=work/dsu/r27/vendor.img; fi
if [[ $release:$partition == r32:product || $release:$partition == r33:product ]]; then baseline_image=work/dsu/r29/product.img; fi
candidate_image="work/dsu/$release/$partition.img"
if [[ $release == r46-avatar || $release == r46-compat ]]; then
    candidate_image="work/dsu/${release}-trial/$partition.img"
fi
# Optional scratch copies avoid walking thousands of files through drvfs.
if [[ $# -eq 4 ]]; then
    baseline_image=$3
    candidate_image=$4
fi
exec 3<"$baseline_image" 4<"$candidate_image"
baseline=/proc/$$/fd/3
candidate=/proc/$$/fd/4
before_verified=$(python3 -B - "$partition" "$baseline" "$baseline_release" "$release" <<'PY'
from pathlib import Path
import sys
from build_dsu import r17_inputs, r18_inputs, r19_inputs, r21_inputs, r22_inputs, r23_inputs, r24_inputs, r25_inputs, r26_inputs, r27_inputs, r28_inputs, r29_inputs, r30_inputs, r31_inputs, r33_baseline, r34_baseline, r35_baseline, r36_baseline, r37_baseline, r38_baseline, r39_baseline, r40_baseline, r41_baseline, r42_baseline, r43_baseline, r44_baseline, r45_baseline, scheduling_inputs
from inspect_dsu_inputs import verify_image
partition, path, release, candidate_release = sys.argv[1:]
if candidate_release == 'r58-background':
    from preflight_r58 import baseline
    _, verified, _ = baseline()
elif candidate_release == 'r57-carrier':
    from preflight_r57 import baseline
    _, verified, _ = baseline()
elif candidate_release == 'r56-touch':
    from preflight_r56 import baseline
    _, verified, _ = baseline()
elif candidate_release == 'r55-recovery':
    from preflight_r55 import baseline
    _, verified, _ = baseline()
elif candidate_release == 'r54-display':
    from preflight_r54 import baseline
    _, verified, _ = baseline()
elif candidate_release == 'r53-stability':
    from preflight_r53 import baseline
    _, verified, _ = baseline()
elif candidate_release == 'r52-daily':
    from preflight_r52 import baseline
    _, verified, _ = baseline()
elif candidate_release == 'r51-card':
    from preflight_r51 import baseline
    _, verified, _ = baseline()
elif candidate_release == 'r50-tree':
    from preflight_r50 import baseline
    _, verified, _ = baseline()
elif candidate_release == 'r49-sim':
    from preflight_r49 import baseline
    _, verified, _ = baseline()
elif candidate_release == 'r48-blur':
    from preflight_r48 import baseline
    _, verified, _ = baseline()
elif candidate_release == 'r47-window':
    from build_dsu import r47_baseline
    _, verified, _ = r47_baseline()
elif candidate_release in ('r46', 'r46-avatar', 'r46-compat'):
    from build_dsu import r46_baseline
    _, verified, _ = r46_baseline()
elif candidate_release == 'r45':
    _, verified, _ = r45_baseline()
elif candidate_release == 'r44':
    _, verified, _ = r44_baseline()
elif candidate_release == 'r43':
    _, verified, _ = r43_baseline()
elif candidate_release == 'r42':
    _, verified, _ = r42_baseline()
elif candidate_release == 'r41':
    _, verified, _ = r41_baseline()
elif candidate_release == 'r40':
    _, verified, _ = r40_baseline()
elif candidate_release == 'r39':
    _, verified, _ = r39_baseline()
elif candidate_release == 'r38':
    _, verified, _ = r38_baseline()
elif candidate_release == 'r37':
    _, verified, _ = r37_baseline()
elif candidate_release == 'r36':
    _, verified, _ = r36_baseline()
elif candidate_release == 'r35':
    _, verified, _ = r35_baseline()
elif candidate_release == 'r34':
    _, verified, _ = r34_baseline()
elif candidate_release == 'r33':
    _, verified, _ = r33_baseline()
elif release == 'r20':
    _, verified, _ = scheduling_inputs('r20', verify=True)
else:
    baseline_inputs = {'r31': r31_inputs, 'r30': r30_inputs, 'r29': r29_inputs, 'r28': r28_inputs, 'r27': r27_inputs, 'r26': r26_inputs, 'r25': r25_inputs, 'r24': r24_inputs, 'r23': r23_inputs, 'r5': r22_inputs, 'r22': r22_inputs, 'r16': r17_inputs, 'r17': r17_inputs, 'r18': r18_inputs, 'r19': r19_inputs, 'r21': r21_inputs}[release]
    _, verified, _ = baseline_inputs(verify=True)
pin = verified[partition + '_a']
print(pin['bytes'], pin['sha256'], end=' ')
verify_image(Path(path), f'{release} {partition}', pin['bytes'], pin['sha256'])
PY
)
read -r before_bytes before_sha256 before_stat <<< "$before_verified"
after_stat=$(python3 -B inspect_dsu_inputs.py image-stat "$candidate")
root=$(mktemp -d)
loops=()
cleanup() {
    local target
    for target in "$root/after" "$root/before"; do
        if mountpoint -q "$target"; then
            if (( EUID == 0 )); then umount -- "$target"; else fusermount3 -u -- "$target"; fi
        fi
    done
    for loop in "${loops[@]}"; do losetup --detach "$loop"; done
    rmdir "$root"/{before,after} "$root"
}
trap cleanup EXIT
mkdir -- "$root"/{before,after}

mount_image() {
    local image=$1 target=$2 identity=$3 loop actual
    local -a fields
    if (( EUID != 0 )); then
        if [[ $baseline_release == r45 || $trial == true ]] && ! command -v erofsfuse >/dev/null; then
            printf '使用本地 FUSE3 + dump.erofs 只读挂载 %s\n' "$target"
            python3 -B r46_mount.py "$image" "$target"
        else
            erofsfuse "$image" "$target" -o ro,nodev,nosuid,noexec
        fi
        if [[ $(python3 -B inspect_dsu_inputs.py image-stat "$image") != "$identity" ]]; then
            printf 'Backing file changed for %s\n' "$image" >&2
            return 1
        fi
        return
    fi
    read -r -a fields <<< "$identity"
    loop=$(losetup --find --show --read-only -- "$image")
    loops+=("$loop")
    actual=$(LC_ALL=C losetup --list --noheadings --raw --output BACK-INO,BACK-MAJ:MIN -- "$loop")
    if [[ "$actual" != "${fields[0]} ${fields[1]}" ]]; then
        printf 'Loop backing file differs from %s\n' "$image" >&2
        exit 1
    fi
    mount --internal-only -t erofs -o ro,nodev,nosuid,noexec -- "$loop" "$target"
}

mount_image "$baseline" "$root/before" "$before_stat"
mount_image "$candidate" "$root/after" "$after_stat"
args=()
if [[ $release == r3[1-9] || $release == r4[0-6] || $baseline_release == r45 || $trial == true ]]; then
    args=(--baseline-image "$baseline" --baseline-identity "$before_stat"
        --baseline-bytes "$before_bytes" --baseline-sha256 "$before_sha256")
fi
if [[ $baseline_release == r45 && $# -eq 4 ]]; then
    args+=(--publish-r46)
fi
python3 -B verify_dsu_r18.py "$partition" "$root/before" "$root/after" "$candidate" "$after_stat" --release "$release" "${args[@]}"
