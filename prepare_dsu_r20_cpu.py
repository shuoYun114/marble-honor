"""Stage the r20 system TAR with the missing Honor cpuctl groups."""
import argparse
from pathlib import Path
from posixpath import normpath
import tarfile

from prepare_dsu_r18 import WORK, replace_tar_entry

SOURCE = WORK / 'r19/system.tar'
DESTINATION = WORK / 'r20/system.tar'
INIT_PATH = 'system/etc/init/hw/init.rc'
CPUCTL = b'/dev/cpuctl/'
ANCHOR = b'chmod 0664 /dev/cpuctl/camera-daemon/cgroup.procs'
GROUPS = (b'graphics', b'high-fg', b'low-fg', b'low-bg', b'audio', b'boost', b'vip')


def cpuctl_setup_commands():
    # Match the camera-daemon directory and membership node permissions.
    for group in GROUPS:
        path = CPUCTL + group
        yield b'mkdir ' + path
        yield b'chown system system ' + path
        for node in (b'tasks', b'cgroup.procs'):
            yield b'chown system system ' + path + b'/' + node
        for node in (b'tasks', b'cgroup.procs'):
            yield b'chmod 0664 ' + path + b'/' + node


def patch_init(content: bytes) -> bytes:
    """Insert one block after the camera-daemon cpuctl setup in on init."""
    lines = content.splitlines(keepends=True)
    group_paths = {CPUCTL + group for group in GROUPS}
    anchor_words = ANCHOR.split()
    anchors = []
    in_init = False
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
        words = command.split()
        if not words:
            continue
        if words[0] in (b'on', b'service', b'import'):
            in_init = words == [b'on', b'init']
        if words == anchor_words:
            anchors.append((index, in_init and start == index))
        if len(words) >= 2 and words[0] == b'mkdir':
            path = words[1].strip(b'"')
            if path.startswith(b'/') and normpath(b'/' + path.lstrip(b'/')) in group_paths:
                raise ValueError(f'Cpuctl group already created in {INIT_PATH}: {path.decode()}')

    if len(anchors) != 1 or not anchors[0][1]:
        raise ValueError(f'Expected exactly one {ANCHOR.decode()} command under on init in {INIT_PATH}')

    anchor = anchors[0][0]
    anchor_line = lines[anchor]
    indent = anchor_line[:len(anchor_line) - len(anchor_line.lstrip(b' \t'))]
    ending = b'\r\n' if anchor_line.endswith(b'\r\n') else b'\n'
    separator = b'' if anchor_line.endswith(b'\n') else ending
    lines.insert(anchor + 1, separator + b''.join(indent + cmd + ending for cmd in cpuctl_setup_commands()))
    return b''.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument('--source', type=Path, default=SOURCE, help='r19 system TAR')
    parser.add_argument('--output', type=Path, default=DESTINATION, help='r20 system TAR')
    args = parser.parse_args(argv)
    try:
        if args.source.resolve() == args.output.resolve():
            raise ValueError('Output TAR path must differ from the source TAR path')
        args.output.parent.mkdir(parents=True, exist_ok=True)
        replace_tar_entry(args.source, args.output, INIT_PATH, patch_init)
    except (OSError, ValueError, tarfile.TarError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
