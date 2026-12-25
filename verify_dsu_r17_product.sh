#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
case "$#:${1-}" in
    0:) partition=product; baseline_release=r16 ;;
    1:--system) partition=system; baseline_release=r15 ;;
    *) printf 'Usage: %s [--system]\n' "$0" >&2; exit 2 ;;
esac
exec 3<"work/dsu/$baseline_release/$partition.img" 4<"work/dsu/r17/$partition.img"
baseline=/proc/$$/fd/3
candidate=/proc/$$/fd/4
after_stat=$(python3 -B inspect_dsu_inputs.py image-stat "$candidate")
if [[ "$partition" == system ]]; then
    before_stat=$(python3 -B -c 'from pathlib import Path; import sys; from prepare_dsu_r17_system import verify_r16_image; verify_r16_image(Path(sys.argv[1]))' "$baseline")
else
    before_stat=$(python3 -B inspect_dsu_inputs.py image-stat "$baseline")
    python3 -B -c 'from pathlib import Path; import sys; from prepare_dsu_r17_product import verify_r16_image; verify_r16_image(Path(sys.argv[1]))' "$baseline"
fi
root=$(mktemp -d)
loops=()
cleanup() {
    umount "$root/after" 2>/dev/null || true
    umount "$root/before" 2>/dev/null || true
    for loop in "${loops[@]}"; do
        losetup --detach "$loop" || true
    done
    rmdir "$root"/{before,after} "$root"
}
trap cleanup EXIT
mkdir "$root"/{before,after}

mount_image() {
    local image=$1 target=$2 expected=$3 loop actual
    local -a fields
    read -r -a fields <<< "$expected"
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
python3 -B - "$root" "$baseline" "$candidate" "$before_stat" "$after_stat" "$partition" <<'PY'
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from inspect_dsu_inputs import image_identity
from verify_bridge import inventory

root, baseline, candidate = map(Path, sys.argv[1:4])
partition = sys.argv[6]
before, after = root / 'before', root / 'after'
if partition == 'system':
    from prepare_dsu_r17_system import (
        BLKIO_ANCHOR, CONFIG_CHECKS, LEGACY_INIT_COMMANDS, MODIFIED_PATHS, RELEASE, WORK,
        blkio_setup_commands, patch_init,
    )
else:
    from prepare_dsu_r17_product import (
        APNS_LABEL, APNS_PATH, DEX_PATHS, DISPLAY_DPI, MODIFIED_PATHS, RELEASE, WORK,
        apns_record, patch_display_density, read_replacements,
    )
    replacements = read_replacements()

full_metadata = partition == 'system'
original = inventory(before, full_metadata=full_metadata)
current = inventory(after, full_metadata=full_metadata)
modified = sorted(path for path in original.keys() | current.keys()
                  if original.get(path) != current.get(path))
if modified != MODIFIED_PATHS:
    raise ValueError(f'Unexpected {partition} changes: {modified[:20]}')
if partition == 'system':
    for path, check in CONFIG_CHECKS.items():
        if path not in original or not stat.S_ISREG(original[path][0]):
            raise ValueError(f'Expected a regular config file in the baseline at {path}')
        check((before / path).read_bytes())
    replacements = {}

for path in modified:
    old, new = original.get(path), current.get(path)
    if partition == 'product' and path == APNS_PATH:
        if old is not None or new is None or new[:3] != (stat.S_IFREG | 0o644, 0, 0):
            raise ValueError(f'Unexpected APN file ownership or mode at {path}')
        label = bytes.fromhex(new[4].get('security.selinux', '')).rstrip(b'\0')
        if label != APNS_LABEL.encode():
            raise ValueError(f'Incorrect APN SELinux label at {path}')
        apns = apns_record((after / path).read_bytes())
        continue
    if old is None or new is None or not stat.S_ISREG(old[0]) or not stat.S_ISREG(new[0]):
        raise ValueError(f'Expected a regular file in both {partition} images at {path}')
    if old[:3] != new[:3] or old[4:] != new[4:]:
        raise ValueError(f'File metadata changed at {path}')
    if partition == 'system':
        replacements[path] = patch_init((before / path).read_bytes())
    expected = replacements[path] if path in replacements else patch_display_density(
        path, (before / path).read_bytes(),
    )
    if (after / path).read_bytes() != expected:
        raise ValueError(f'Incorrect r17 {partition} content at {path}')

if partition == 'product':
    for path in DEX_PATHS:
        with ZipFile(before / path) as previous, ZipFile(after / path) as updated:
            if previous.read('classes.dex') == updated.read('classes.dex'):
                raise ValueError(f'The r17 APK still contains the r16 executable code at {path}')

with candidate.open('rb') as stream:
    digest = file_digest(stream, 'sha256').hexdigest()
    image_size = os.fstat(stream.fileno()).st_size
for image, expected in zip((baseline, candidate), sys.argv[4:6]):
    if ' '.join(map(str, image_identity(image.stat()))) != expected:
        raise ValueError(f'{partition.capitalize()} image changed during readback: {image}')
report = {'release': RELEASE, 'modified_paths': modified, 'unrelated_differences': [],
          'paths_compared': len(original), 'bytes': image_size, 'sha256': digest}
if partition == 'system':
    report['removed_init_commands'] = [command.decode() for command in LEGACY_INIT_COMMANDS]
    report['blkio_setup_after'] = BLKIO_ANCHOR.decode()
    report['blkio_setup_commands'] = blkio_setup_commands()
else:
    report['apk_sha256'] = {path: sha256(content).hexdigest() for path, content in replacements.items()}
    report['display_dpi'] = DISPLAY_DPI
    report['apns'] = apns
report_text = json.dumps(report, indent=2)
report_name = f'{partition}-verification.json'
with TemporaryDirectory(dir=WORK) as staging:
    pending = Path(staging) / report_name
    pending.write_text(report_text + '\n')
    pending.replace(WORK / report_name)
print(report_text)
PY
