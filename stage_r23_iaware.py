#!/usr/bin/env python3
"""Remove unavailable legacy cgroup setup from the pinned r22 iAware init RC."""

from hashlib import sha256
from pathlib import Path

WORK = Path(__file__).resolve().parent / 'work/dsu'
INIT_PATH = 'etc/init/init.honor.iaware.a53.rc'
INIT_SOURCE = WORK / 'scheduling-reference/r22-init.honor.iaware.a53.rc'
INIT_SHA256 = '205bc312ffca9975a8e926273154127db20ec55cef5cee1ef46c8119928cfd0a'

# Lunaris uses uclamp and has neither schedtune nor the iolimit controller.
LEGACY_ROOTS = (b'/dev/stune', b'/dev/iolimit')
PATH_INDEX = {b'mkdir': 1, b'chown': 3, b'chmod': 2, b'mount': 3, b'write': 1}


def patch_init(content: bytes) -> bytes:
    """Delete only legacy cgroup command lines from the unconditional init action."""
    digest = sha256(content).hexdigest()
    if digest != INIT_SHA256:
        raise ValueError(f'r22 {INIT_PATH} SHA-256 {digest} does not match {INIT_SHA256}')

    kept = []
    in_init = False
    for line in content.splitlines(keepends=True):
        # The pinned source uses unquoted, single-line commands.
        words = line.split()
        if words:
            command = words[0]
            if command in (b'on', b'service', b'import'):
                in_init = words == [b'on', b'init']
            index = PATH_INDEX.get(command)
            if in_init and index is not None and len(words) > index:
                path = words[index]
                if any(path == root or path.startswith(root + b'/') for root in LEGACY_ROOTS):
                    continue
        kept.append(line)
    return b''.join(kept)
