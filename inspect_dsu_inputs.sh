#!/usr/bin/env bash
# Use from WSL with EROFS and loop-device support.
set -euo pipefail

if [[ ${1-} == -h || ${1-} == --help ]]; then
    printf '%s\n' \
        'Usage (WSL): sudo bash inspect_dsu_inputs.sh [--aapt2 PATH] [--apksigner PATH] [--stage-leica PACKAGE]' \
        'Verify and mount the pinned images read-only in a private mount namespace.' \
        'Write a JSON inventory to stdout, or a donor ZIP with --stage-leica and both Linux SDK tools.'
    exit 0
fi
if (( EUID != 0 )); then
    printf '%s\n' 'Run inspect_dsu_inputs.sh as root in WSL (see --help).' >&2
    exit 1
fi

project=$(cd -- "$(dirname -- "$0")" && pwd -P)
exec unshare --mount --propagation private -- bash -s -- "$project" "$@" <<'NAMESPACE'
set -euo pipefail
project=$1
shift
helper=$project/inspect_dsu_inputs.py
pins=$(python3 -B "$helper" pins "$@")

scratch=
mounts=()
loops=()
sources=()
identities=()
scanner_pid=
report=
cleanup() {
    local status=$? failed=0 i target
    trap - EXIT
    trap '' HUP INT TERM
    set +u
    if [[ -n "$scanner_pid" ]]; then
        kill -TERM -- "-$scanner_pid" 2>/dev/null || kill -TERM -- "$scanner_pid" 2>/dev/null || true
        wait "$scanner_pid" 2>/dev/null || true
    fi
    if [[ -n "$report" ]]; then
        rm -f -- "$report" || failed=1
    fi
    for ((i=${#mounts[@]} - 1; i >= 0; i--)); do
        target=${mounts[i]}
        if mountpoint -q -- "$target"; then
            umount -- "$target" || umount --lazy -- "$target" || failed=1
        fi
    done
    for ((i=${#loops[@]} - 1; i >= 0; i--)); do
        losetup --detach "${loops[i]}" || failed=1
    done
    for target in "${mounts[@]}"; do
        if [[ -d "$target" ]]; then
            rmdir -- "$target" || failed=1
        fi
    done
    if [[ -n "$scratch" ]]; then
        rmdir -- "$scratch" || failed=1
    fi
    if (( status == 0 && failed != 0 )); then
        status=1
    fi
    exit "$status"
}
trap cleanup EXIT
# Record interrupts during setup so cleanup has the loop/mount identifiers.
interrupted=0
trap 'interrupted=129' HUP
trap 'interrupted=130' INT
trap 'interrupted=143' TERM
check_interrupt() {
    if (( interrupted != 0 )); then
        exit "$interrupted"
    fi
}

scratch=$(
    trap '' HUP INT TERM
    exec mktemp -d /tmp/inspect-dsu.XXXXXXXX
)
report=$scratch/scan-output
while IFS=$'\t' read -r label image bytes sha256; do
    check_interrupt
    source=$project/$image
    if [[ ! -f "$source" || -L "$source" ]]; then
        printf 'Expected a regular image file: %s\n' "$source" >&2
        exit 1
    fi
    exec {source_fd}<"$source"
    pinned=/proc/$$/fd/$source_fd
    if [[ ! -f "$pinned" ]]; then
        printf 'Opened image is not a regular file: %s\n' "$source" >&2
        exit 1
    fi
    identity=$(python3 -B "$helper" verify-image "$pinned" "$image" "$bytes" "$sha256")
    check_interrupt

    loop=$(
        trap '' HUP INT TERM
        exec losetup --find --show --read-only -- "$pinned"
    )
    loops+=("$loop")
    check_interrupt
    # losetup can canonicalize its input path. Confirm the actual backing file.
    backing=$(LC_ALL=C losetup --list --noheadings --raw --output BACK-INO,BACK-MAJ:MIN -- "$loop")
    read -r backing_inode backing_device <<< "$backing"
    read -r -a source_fields <<< "$identity"
    if [[ "$backing_inode $backing_device" != "${source_fields[0]} ${source_fields[1]}" ]]; then
        printf 'Loop backing file differs from the verified image: %s\n' "$source" >&2
        exit 1
    fi
    sources+=("$pinned")
    identities+=("$identity")

    target=$scratch/$label
    mounts+=("$target")
    mkdir -- "$target"
    mount --internal-only -t erofs -o ro,nodev,nosuid,noexec -- "$loop" "$target"
    check_interrupt
done <<< "$pins"

# Give the scanner and its APK tools their own process group for cancellation.
setsid python3 -B "$helper" scan --verified-pins "$pins" "$scratch" "$@" </dev/null >"$report" &
scanner_pid=$!
check_interrupt
scan_status=0
wait "$scanner_pid" || scan_status=$?
check_interrupt
scanner_pid=
if (( scan_status != 0 )); then
    exit "$scan_status"
fi

# Verify the same open source files again before publishing the inventory.
for i in "${!sources[@]}"; do
    current=$(python3 -B "$helper" image-stat "${sources[i]}")
    if [[ "$current" != "${identities[i]}" ]]; then
        printf 'Source image changed during inspection: %s\n' "${sources[i]}" >&2
        exit 1
    fi
    check_interrupt
done
cat -- "$report"
NAMESPACE
