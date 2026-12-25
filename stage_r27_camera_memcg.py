"""Remove the legacy camera memory cgroup write from the pinned r22 vendor init RC."""

from hashlib import sha256
from pathlib import Path

WORK = Path(__file__).resolve().parent / 'work/dsu'
INIT_PATH = 'etc/init/hw/init.target.rc'
INIT_SOURCE = WORK / 'scheduling-reference/a33-vendor' / INIT_PATH
INIT_SHA256 = '23ea52a6814daaa934a57f5be0579f337540be15f28629c88cce98f4f6010a94'

EARLY_INIT_PREFIX = [
    b'on early-init\n',
    b'    write /proc/sys/kernel/printk_devkmsg ratelimited\n',
    b'    export MEMTAG_OPTIONS off\n',
]
LEGACY_WRITE = b'    write /dev/memcg/camera/provider/memory.soft_limit_in_bytes 36818038505472\n'


def patch_init(content: bytes) -> bytes:
    """Delete only the legacy soft-limit command from the early-init action."""
    digest = sha256(content).hexdigest()
    if digest != INIT_SHA256:
        raise ValueError(f'r22 {INIT_PATH} SHA-256 {digest} does not match {INIT_SHA256}')

    lines = content.splitlines(keepends=True)
    if lines.count(LEGACY_WRITE) != 1:
        raise ValueError(f'Expected exactly one legacy camera memcg write in {INIT_PATH}')
    index = lines.index(LEGACY_WRITE)
    if lines[index - len(EARLY_INIT_PREFIX):index] != EARLY_INIT_PREFIX:
        raise ValueError(f'Expected the legacy camera memcg write under on early-init in {INIT_PATH}')
    del lines[index]
    return b''.join(lines)
