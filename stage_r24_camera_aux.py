"""Add the A3.3 Leica package to Honor's auxiliary camera list."""
from hashlib import sha256
from pathlib import Path
import re

WORK = Path(__file__).resolve().parent / 'work/dsu'
PROP_PATH = 'etc/build.prop'
PROP_SOURCE = WORK / 'camera-reference/r23-system-ext-build.prop'
PROP_SHA256 = '50c4a9a0db317f7e55fb67f447d0bbb97e9080377589b2f91d0ae2881c2ff195'
PROPERTY = b'ro.camera.aux.packagelist'
CAMERA = b'com.android.camera'


def patch_aux_camera(content: bytes) -> bytes:
    digest = sha256(content).hexdigest()
    if digest != PROP_SHA256:
        raise ValueError(f'Unexpected r23 {PROP_PATH} SHA-256 {digest}')
    lines = content.splitlines(keepends=True)
    matches = [i for i, line in enumerate(lines) if line.partition(b'=')[0].strip() == PROPERTY]
    if len(matches) != 1:
        raise ValueError('Expected one Honor auxiliary camera package list')
    index = matches[0]
    line = lines[index]
    data = line.rstrip(b'\r\n')
    prefix = PROPERTY + b'='
    packages = data.removeprefix(prefix).split(b',')
    if (not data.startswith(prefix) or CAMERA in packages or b'com.hihonor.camera' not in packages
            or len(set(packages)) != len(packages)
            or not all(re.fullmatch(rb'[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)*', name) for name in packages)):
        raise ValueError('Unexpected contents of the Honor auxiliary camera list')
    lines[index] = data + b',' + CAMERA + line[len(data):]
    return b''.join(lines)
