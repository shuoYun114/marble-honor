"""Assemble a marble LP image for offline inspection, with no device interaction."""
import argparse
import json
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parent
IMAGE_NAME = 'marble-magicos11-slim-OFFLINE-ONLY.super.sparse.img'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('lpmake', type=Path)
    parser.add_argument('--policy-bridge', action='store_true', help='Use the experimental system_ext policy bridge')
    args = parser.parse_args()
    target = json.loads((ROOT / 'layout/report.json').read_text())['target']
    images = {part: ROOT / f'work/base/{part}.img' for part in ('odm', 'vendor', 'vendor_dlkm')}
    images.update(system=ROOT/'work/slim/system.img', system_ext=ROOT/'candidate/system_ext.img', product=ROOT/'work/honor/product.img')
    output = ROOT / 'work/slim/assembled'
    if args.policy_bridge:
        images['system_ext'] = ROOT / 'work/slim/bridge/system_ext.img'
        output = ROOT / 'work/slim/assembled-bridge'
    output.mkdir(exist_ok=True)
    destination = output / (IMAGE_NAME.replace('-slim-', '-slim-bridge-') if args.policy_bridge else IMAGE_NAME)
    temporary = output / 'super.partial'
    if destination.exists():
        raise FileExistsError(destination)
    command = [str(args.lpmake.resolve()), f'--device-size={target["file_and_device_bytes"]}',
               f'--alignment={target["extent_start_alignment_bytes"]}',
               f'--metadata-size={target["metadata_max_bytes_per_slot"]}',
               f'--metadata-slots={target["metadata_slots"]}', '--virtual-ab', '--sparse',
               f'--output={temporary.relative_to(ROOT).as_posix()}']
    for group, info in target['groups'].items():
        if group != 'default':
            command.append(f'--group={group}:{info["maximum_bytes"]}')
    for name, image in sorted(images.items()):
        size = image.stat().st_size
        if size == 0 or size % target['logical_block_bytes']:
            raise ValueError(f'{image.name} is empty or unaligned')
        command.extend((f'--partition={name}_a:readonly:{size}:qti_dynamic_partitions_a',
                        f'--partition={name}_b:readonly:0:qti_dynamic_partitions_b',
                        f'--image={name}_a={image.relative_to(ROOT).as_posix()}'))
    subprocess.run(command, cwd=ROOT, check=True)
    temporary.replace(destination)
    print(destination)


if __name__ == '__main__':
    main()
