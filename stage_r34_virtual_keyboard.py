"""Route the pinned r25 lazy keyboard service to the system-background cpuset."""

from hashlib import sha256

INIT_PATH = 'system/etc/init/virtual_keyboard.rc'
INIT_SHA256 = 'a005543ca228680574968e7a4dde95d30a2261f97fd677dd89a922764fbc4ac6'
INIT_PATCHED_SHA256 = '5bd9e93f2f1d2d07fc574d6e18a0bc0e4d6a162db28704488e93d3d4ea8a24af'

_SERVICE = b'service vendor.virtual_keyboard /system/bin/virtual_keyboard\r\n'
_WRITEPID = b'    writepid /dev/cpuset/system/tasks\r\n'
_TASK_PROFILE = b'    task_profiles ServiceCapacityLow\r\n'


def patch_init(content: bytes) -> bytes:
    """Replace only the keyboard service's legacy cpuset directive."""
    digest = sha256(content).hexdigest()
    if digest != INIT_SHA256:
        raise ValueError(f'r25 {INIT_PATH} SHA-256 {digest} does not match {INIT_SHA256}')

    lines = content.splitlines(keepends=True)
    if lines.count(_WRITEPID) != 1:
        raise ValueError(f'Expected exactly one legacy writepid line in {INIT_PATH}')
    index = lines.index(_WRITEPID)
    section = None
    for line in reversed(lines[:index]):
        words = line.split(maxsplit=1)
        if words and words[0] in (b'service', b'on', b'import'):
            section = line
            break
    if section != _SERVICE or lines.count(_SERVICE) != 1:
        raise ValueError(f'Expected writepid under the unique service vendor.virtual_keyboard in {INIT_PATH}')

    # ServiceCapacityLow joins the declared system-background cpuset.
    lines[index] = _TASK_PROFILE
    patched = b''.join(lines)
    digest = sha256(patched).hexdigest()
    if digest != INIT_PATCHED_SHA256:
        raise ValueError(f'r34 {INIT_PATH} SHA-256 {digest} does not match {INIT_PATCHED_SHA256}')
    return patched
