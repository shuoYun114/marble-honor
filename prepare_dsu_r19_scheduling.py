"""Stage the r19 system TAR with the missing Honor cpuset groups."""
from posixpath import normpath

from prepare_dsu_r18 import WORK, replace_tar_entry

SOURCE = WORK / 'r18/system.tar'
DESTINATION = WORK / 'r19/system.tar'
INIT_PATH = 'system/etc/init/hw/init.rc'
CPUSET = b'/dev/cpuset/'
ANCHOR = b'copy /dev/cpuset/mems /dev/cpuset/camera-daemon/mems'

# Use initialized peers as boot-time semantic fallbacks for the Honor profiles.
# Graphics compositors and boost/VIP use the top-app mask, foreground classes
# and audio use the foreground mask, and low-background uses background.
# hwrme.rc handles vip/cpus permissions later in init.
MASK_PEERS = {
    b'graphics': b'top-app',
    b'high-fg': b'foreground',
    b'low-fg': b'foreground',
    b'low-bg': b'background',
    b'audio': b'foreground',
    b'boost': b'top-app',
    b'vip': b'top-app',
}


def cpuset_setup_commands():
    for group, peer in MASK_PEERS.items():
        path = CPUSET + group
        yield b'mkdir ' + path
        for mask in (b'cpus', b'mems'):
            yield b'copy ' + CPUSET + peer + b'/' + mask + b' ' + path + b'/' + mask
        yield b'chown system system ' + path
        for node in (b'tasks', b'cgroup.procs'):
            yield b'chown system system ' + path + b'/' + node
            yield b'chmod 0664 ' + path + b'/' + node


def patch_init(content):
    """Insert the setup after the unique camera-daemon anchor in on init."""
    lines = content.splitlines(keepends=True)
    group_paths = {CPUSET + group for group in MASK_PEERS}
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
        if words == ANCHOR.split():
            anchors.append((index, in_init and start == index))
        if len(words) >= 2 and words[0] == b'mkdir':
            path = words[1].strip(b'"')
            if path.startswith(b'/') and normpath(b'/' + path.lstrip(b'/')) in group_paths:
                raise ValueError(f'Cpuset group already created in {INIT_PATH}: {path.decode()}')

    if len(anchors) != 1 or not anchors[0][1]:
        raise ValueError(f'Expected exactly one {ANCHOR.decode()} command under on init in {INIT_PATH}')

    anchor = anchors[0][0]
    anchor_line = lines[anchor]
    indent = anchor_line[:len(anchor_line) - len(anchor_line.lstrip(b' \t'))]
    ending = b'\r\n' if anchor_line.endswith(b'\r\n') else b'\n'
    separator = b'' if anchor_line.endswith(b'\n') else ending
    lines.insert(anchor + 1, separator + b''.join(indent + cmd + ending for cmd in cpuset_setup_commands()))
    return b''.join(lines)


def main():
    DESTINATION.parent.mkdir(parents=True, exist_ok=True)
    replace_tar_entry(SOURCE, DESTINATION, INIT_PATH, patch_init)


if __name__ == '__main__':
    main()
