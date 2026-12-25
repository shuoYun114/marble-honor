"""Append the pinned A3.3 Leica camera JNI inputs to a system_ext tar."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from posixpath import normpath
from shutil import copyfile
import tarfile
from tempfile import TemporaryDirectory

DONOR_DIR = Path(__file__).resolve().parent / 'work/dsu/camera-reference/algoup'
JNI_PATH = 'lib64/libcamera_algoup_jni.xiaomi.so'
LIBRARY_SHA256 = {
    JNI_PATH: 'f0f010276dc3e37615041388e1fc63f7e967d5c8433babc63976ca68ce0291d4',
    'lib64/libmicampostproc_client.so': '54772dd2f471db479b86dbee43165a0561553e8de538e62106ddb5e97d01b93f',
    'lib64/vendor.xiaomi.hardware.campostproc@1.0.so': 'ba2796acf4dbb0a8cb3435051ce9165f4a35f80297786d9ef0a8df2e16428c03',
}
PUBLIC_LIST_PATH = 'etc/public.libraries-xiaomi.txt'
LABELS = {
    **dict.fromkeys(LIBRARY_SHA256, 'u:object_r:system_lib_file:s0'),
    PUBLIC_LIST_PATH: 'u:object_r:system_file:s0',
}
BASELINE_MTIME = 1533657660
SELINUX_KEYS = ('RHT.security.selinux', 'SCHILY.xattr.security.selinux')


def payloads() -> dict[str, bytes]:
    """Return the three donor libraries and the one-line public library list."""
    result = {}
    for path, expected in LIBRARY_SHA256.items():
        donor = DONOR_DIR / Path(path).name
        data = donor.read_bytes()
        digest = sha256(data).hexdigest()
        if digest != expected:
            raise ValueError(f'{donor}: SHA-256 {digest} does not match {expected}')
        result[path] = data
    result[PUBLIC_LIST_PATH] = (Path(JNI_PATH).name + '\n').encode('ascii')
    return result


def stage(source_tar, destination_tar) -> None:
    """Append the four files while retaining the original tar records verbatim."""
    source_tar, destination_tar = Path(source_tar), Path(destination_tar)
    if source_tar.resolve() == destination_tar.resolve():
        raise ValueError('Source and destination tar paths must differ')
    additions = payloads()
    with TemporaryDirectory(dir=destination_tar.parent) as tmp:
        pending = Path(tmp) / destination_tar.name
        copyfile(source_tar, pending)
        with tarfile.open(pending, 'a', format=tarfile.PAX_FORMAT) as archive:
            for member in archive.getmembers():
                path = normpath('/' + member.name).lstrip('/')
                if path in additions:
                    raise ValueError(f'System_ext TAR already contains {path}')
            for path, data in additions.items():
                member = tarfile.TarInfo(f'./{path}')
                member.mode = 0o644
                member.uid = member.gid = 0
                member.mtime = BASELINE_MTIME
                member.size = len(data)
                member.pax_headers = dict.fromkeys(SELINUX_KEYS, LABELS[path])
                # Global PAX values would otherwise override the new file headers.
                fields = {'path': member.name, 'linkpath': '', 'uname': '', 'gname': '',
                          'uid': '0', 'gid': '0', 'mtime': str(member.mtime), 'size': str(member.size)}
                member.pax_headers.update((key, value) for key, value in fields.items()
                                          if key in archive.pax_headers)
                archive.addfile(member, BytesIO(data))
        pending.replace(destination_tar)
