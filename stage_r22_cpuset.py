#!/usr/bin/env python3
"""Stage a boot-complete cpuset snapshot in the pinned r21 vendor init RC."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from posixpath import normpath
import shlex
from tempfile import TemporaryDirectory

WORK = Path(__file__).resolve().parent / 'work/dsu'
INIT_SOURCE = WORK / 'scheduling-reference/r21-init.oddo.rc'
INIT_SHA256 = 'b979b81c384f3240d3bfc9e133a040cbc73a95ce1def526a7d41a1699a5e74d7'
INIT_PATH = 'etc/init/init.oddo.rc'
OUTPUT = WORK / 'r22/init.oddo.rc'

BOOT_COMPLETED = ['on', 'property:sys.boot_completed=1']
ANCHOR = 'write /dev/cpuset/h-background/cpus 0-6'
ANCHOR_WORDS = ANCHOR.split()
CPUSET = '/dev/cpuset/'
MASK_PEERS = {'high-fg': 'foreground', 'low-fg': 'foreground', 'low-bg': 'background'}
TARGETS = {f'{CPUSET}{group}/cpus' for group in MASK_PEERS}
# Init's write takes the destination first. Its copy commands take it second.
DESTINATION_INDEX = {'write': 1, 'copy': 2, 'copy_per_line': 2}


def patch_init(content: bytes) -> bytes:
    """Insert the snapshot immediately after the vendor h-background write."""
    digest = sha256(content).hexdigest()
    if digest != INIT_SHA256:
        raise ValueError(f'r21 {INIT_PATH} SHA-256 {digest} does not match {INIT_SHA256}')

    lines = content.splitlines(keepends=True)
    anchors = []
    boot_actions = 0
    in_boot_completed = False
    pending = None
    for index, line in enumerate(lines):
        command = line.rstrip(b'\r\n')
        if pending is None:
            if command.lstrip().startswith(b'#'):
                continue
            start = index
        else:
            command = pending + command.lstrip(b' \t')
        if command.endswith(b'\\'):
            pending = command[:-1]
            continue
        pending = None
        words = shlex.split(command.decode('latin-1'), comments=True)
        if not words:
            continue
        kind = words[0]
        if kind in ('on', 'service', 'import'):
            in_boot_completed = words == BOOT_COMPLETED
            boot_actions += in_boot_completed
        if words == ANCHOR_WORDS:
            anchors.append((index, in_boot_completed and start == index))

        destination_index = DESTINATION_INDEX.get(kind)
        if destination_index is not None and len(words) > destination_index:
            path = words[destination_index]
            if path.startswith('/') and normpath('/' + path.lstrip('/')) in TARGETS:
                raise ValueError(f'Competing cpuset write in {INIT_PATH}: {path}')

    if boot_actions != 1 or len(anchors) != 1 or not anchors[0][1]:
        raise ValueError(f'Expected exactly one {ANCHOR} under the unconditional '
                         f'{" ".join(BOOT_COMPLETED)} action in {INIT_PATH}')

    index = anchors[0][0]
    anchor_line = lines[index]
    indent = anchor_line[:len(anchor_line) - len(anchor_line.lstrip(b' \t'))]
    ending = b'\r\n' if anchor_line.endswith(b'\r\n') else b'\n'
    separator = b'' if anchor_line.endswith(b'\n') else ending
    commands = ['# Boot snapshot. Later asynchronous policy may update these masks.']
    commands.extend(f'copy {CPUSET}{peer}/cpus {CPUSET}{group}/cpus' for group, peer in MASK_PEERS.items())
    lines.insert(index + 1, separator + b''.join(indent + command.encode() + ending for command in commands))
    return b''.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=INIT_SOURCE, help='pinned r21 vendor init RC')
    parser.add_argument('--output', type=Path, default=OUTPUT, help='r22 candidate init RC path')
    args = parser.parse_args(argv)

    try:
        if args.output.resolve() in (args.input.resolve(), INIT_SOURCE.resolve()):
            raise ValueError('Candidate path must differ from the reference init RC path')
        candidate = patch_init(args.input.read_bytes())
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=args.output.parent) as staging:
            pending = Path(staging) / args.output.name
            pending.write_bytes(candidate)
            pending.replace(args.output)
    except (OSError, ValueError) as error:
        parser.error(str(error))

    print(json.dumps({'output': str(args.output), 'input_sha256': INIT_SHA256,
                      'sha256': sha256(candidate).hexdigest()}, indent=2))


if __name__ == '__main__':
    main()
