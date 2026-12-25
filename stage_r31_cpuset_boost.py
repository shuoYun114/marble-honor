"""Keep the vendor foreground/boost cpuset within its parent at boot."""

from hashlib import sha256
from pathlib import Path

_REFERENCE = Path(__file__).resolve().parent / 'work/dsu/scheduling-reference'
TARGET_PATH = 'etc/init/hw/init.target.rc'
TARGET_SOURCE = _REFERENCE / 'r27-init.target.rc'
TARGET_SHA256 = 'fd60dbfe30d67c67775b7d2a688c90649586c5fbc48bf0ed784020c8bb86f1e3'
TARGET_PATCHED_SHA256 = '83ea6ea157fb7fc05067a80cae7823670d2a18a2f51a96d00b0d9df723169ea8'
ODDO_PATH = 'etc/init/init.oddo.rc'
ODDO_SOURCE = _REFERENCE / 'r22-init.oddo.rc'  # Identical in the r27 vendor image.
ODDO_SHA256 = '9fd9af715763282cf4c01a73c59ebd06b0e4a0f4c7e4bd2cd4e1ba28c9c1a490'
ODDO_PATCHED_SHA256 = '5d28776830a74fd19c51aebcff56218db477ff1194d02b5cd814f64264b4ad28'

_INIT = b'on init\n'
_BOOST_MKDIR = b'    mkdir /dev/cpuset/foreground/boost\n'
_TARGET_SETUP_BEFORE = (
    _BOOST_MKDIR,
    b'    copy /dev/cpuset/cpus /dev/cpuset/foreground/boost/cpus\n',
    b'    copy /dev/cpuset/mems /dev/cpuset/foreground/boost/mems\n',
)
TARGET_SETUP_AFTER = (
    _BOOST_MKDIR,
    b'    copy /dev/cpuset/foreground/cpus /dev/cpuset/foreground/boost/cpus\n',
    b'    copy /dev/cpuset/foreground/mems /dev/cpuset/foreground/boost/mems\n',
)

BOOT_COMPLETED = b'on property:sys.boot_completed=1\n'
FOREGROUND_BOOT_WRITE = b'    write /dev/cpuset/foreground/cpus 1-7\n'
BOOST_BOOT_WRITE = b'    write /dev/cpuset/foreground/boost/cpus 1-7\n'
SNAPSHOT_COPIES = (
    b'    copy /dev/cpuset/foreground/cpus /dev/cpuset/high-fg/cpus\n',
    b'    copy /dev/cpuset/foreground/cpus /dev/cpuset/low-fg/cpus\n',
    b'    copy /dev/cpuset/background/cpus /dev/cpuset/low-bg/cpus\n',
)
_ODDO_BOOT_SEQUENCE = (
    FOREGROUND_BOOT_WRITE,
    b'    write /dev/cpuset/h-foreground/cpus 1-7\n',
    b'    write /dev/cpuset/system-background/cpus 1-5\n',
    b'    write /dev/cpuset/background/cpus 1-3\n',
    b'    write /dev/cpuset/h-background/cpus 0-6\n',
    b'    # Boot snapshot. Later asynchronous policy may update these masks.\n',
    *SNAPSHOT_COPIES,
    b'    exec_background u:r:init:s0 root shell -- /vendor/bin/init.oddo.sh "bootc"\n',
)


def _checked_block(content: bytes, path: str, pin: str, action: bytes,
                   block: tuple[bytes, ...]) -> tuple[list[bytes], int]:
    digest = sha256(content).hexdigest()
    if digest != pin:
        raise ValueError(f'{path} SHA-256 {digest} does not match {pin}')

    # Both pinned files use single-line section headers and commands here.
    lines = content.splitlines(keepends=True)
    if lines.count(action) == 1 and all(lines.count(line) == 1 for line in block):
        index = lines.index(block[0])
        for line in reversed(lines[:index]):
            words = line.split(maxsplit=1)
            if words and words[0] in (b'on', b'service', b'import'):
                if line == action and tuple(lines[index:index + len(block)]) == block:
                    return lines, index
                break
    raise ValueError(f'Expected one ordered cpuset block under {action.decode().strip()} in {path}')


def patch_init_target(content: bytes) -> bytes:
    """Seed foreground/boost from its immediate parent during on init."""
    lines, index = _checked_block(content, TARGET_PATH, TARGET_SHA256, _INIT, _TARGET_SETUP_BEFORE)
    lines[index:index + len(_TARGET_SETUP_BEFORE)] = TARGET_SETUP_AFTER
    return b''.join(lines)


PATCHED_SHA256 = {
    TARGET_PATH: TARGET_PATCHED_SHA256,
    ODDO_PATH: ODDO_PATCHED_SHA256,
}


def patch_init_oddo(content: bytes) -> bytes:
    """Narrow the child before its parent and before the r22 snapshots."""
    lines, index = _checked_block(content, ODDO_PATH, ODDO_SHA256, BOOT_COMPLETED, _ODDO_BOOT_SEQUENCE)
    if BOOST_BOOT_WRITE in lines:
        raise ValueError(f'Unexpected existing boost boot write in {ODDO_PATH}')
    # Cpuset v1 rejects shrinking the parent below an existing child mask.
    lines.insert(index, BOOST_BOOT_WRITE)
    return b''.join(lines)
