"""Add the measured marble panel configurations and the original signed WebView APK."""
import argparse
from hashlib import file_digest
from io import BytesIO
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parent
WORK = ROOT / 'work/dsu/r7'
DISPLAY_REFERENCE = ROOT / 'work/dsu/lunaris-display'
APK = ROOT / 'work/dsu/r6/webview/WebViewGoogle.apk'
APK_PATH = 'app/WebViewGoogle/WebViewGoogle.apk'
PANEL_NAMES = ('display_id_4630946370515662721.xml', 'display_id_4630946480857061761.xml')
PANEL_PATHS = {f'etc/displayconfig/{name}': DISPLAY_REFERENCE / name for name in PANEL_NAMES}
USER_CONFIG_PATH = 'etc/sysconfig/marble-webview.xml'
USER_CONFIG = b'''<?xml version="1.0" encoding="utf-8"?>
<config>
    <install-in-user-type package="com.google.android.webview">
        <install-in user-type="SYSTEM" />
        <install-in user-type="FULL" />
        <install-in user-type="PROFILE" />
    </install-in-user-type>
</config>
'''
LABEL = 'u:object_r:system_file:s0'
BUILD_PROP = 'etc/build.prop'
R8_WORK = ROOT / 'work/dsu/r8'
OVERLAY_PATH = 'overlay/MarblePanelOverlay.apk'
DEVICE_PROPERTIES = {
    b'ro.product.brand': b'Redmi',
    b'ro.product.manufacturer': b'Xiaomi',
    b'ro.product.model': b'23049RAD8C',
    b'ro.product.marketname': b'Redmi Note 12 Turbo',
}


def set_device_identity(content):
    lines = content.splitlines()
    if any(line.partition(b'=')[0].strip() in DEVICE_PROPERTIES for line in lines):
        raise ValueError('Unexpected device-identity property in product build.prop')
    properties = b''.join(key + b'=' + value + b'\n' for key, value in DEVICE_PROPERTIES.items())
    return content.rstrip(b'\n') + b'\n\n' + properties


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device-info', action='store_true', help='Add the real model and marble panel overlay to r7')
    if parser.parse_args().device_info:
        build_device_info_product()
        return
    assets = {
        APK: 'e5c8ac7695faf8dcd860e0f83520ca7b3b33d1652c6be51e481178b02bb432a0',
        DISPLAY_REFERENCE / PANEL_NAMES[0]: '8091bf5a50f0af6852870853262f44c8d1abd45338e35614c69059c001c5974d',
        DISPLAY_REFERENCE / PANEL_NAMES[1]: 'fefa954e9dac1f189de6c549900dc793ac05fbf179c842f274146869832ef555',
    }
    for path, digest in assets.items():
        with path.open('rb') as stream:
            if file_digest(stream, 'sha256').hexdigest() != digest:
                raise ValueError(f'Unexpected asset hash: {path.name}')
    WORK.mkdir(exist_ok=True)
    files = {APK_PATH: APK, **PANEL_PATHS}
    new_dirs = ('app/WebViewGoogle', 'etc/displayconfig')
    additions = set(files) | set(new_dirs) | {USER_CONFIG_PATH}
    temporary = WORK / 'product.tar.partial'
    with tarfile.open(ROOT / 'work/dsu/r6/product.tar', 'r|') as before:
        with tarfile.open(temporary, 'w|', format=tarfile.PAX_FORMAT) as after:
            for member in before:
                if member.name.removeprefix('./') in additions:
                    raise ValueError(f'Entry already exists: {member.name}')
                after.addfile(member, before.extractfile(member) if member.isfile() else None)
            for directory in new_dirs:
                add(after, directory, None, 0)
            for name, path in files.items():
                with path.open('rb') as stream:
                    add(after, name, stream, path.stat().st_size)
            add(after, USER_CONFIG_PATH, BytesIO(USER_CONFIG), len(USER_CONFIG))
    temporary.replace(WORK / 'product.tar')


def build_device_info_product():
    overlay = R8_WORK / 'overlay/MarblePanelOverlay.apk'
    temporary = R8_WORK / 'product.tar.partial'
    updated = False
    with tarfile.open(WORK / 'product.tar', 'r|') as before:
        with tarfile.open(temporary, 'w|', format=tarfile.PAX_FORMAT) as after:
            for member in before:
                path = member.name.removeprefix('./')
                if path in ('overlay', OVERLAY_PATH):
                    raise ValueError(f'Unexpected pre-existing overlay entry: {path}')
                data = before.extractfile(member) if member.isfile() else None
                if path == BUILD_PROP:
                    if data is None or updated:
                        raise ValueError('Unexpected product build.prop entry')
                    new_data = set_device_identity(data.read())
                    member.size = len(new_data)
                    member.pax_headers.pop('size', None)
                    data = BytesIO(new_data)
                    updated = True
                after.addfile(member, data)
            if not updated:
                raise ValueError('Missing product build.prop')
            add(after, 'overlay', None, 0)
            with overlay.open('rb') as stream:
                add(after, OVERLAY_PATH, stream, overlay.stat().st_size)
    temporary.replace(R8_WORK / 'product.tar')


def add(archive, name, stream, length):
    entry = tarfile.TarInfo('./' + name)
    entry.type = tarfile.DIRTYPE if stream is None else tarfile.REGTYPE
    entry.mode = 0o755 if stream is None else 0o644
    entry.size = length
    entry.mtime = 1533657660
    entry.pax_headers = {'SCHILY.xattr.security.selinux': LABEL}
    archive.addfile(entry, stream)


if __name__ == '__main__':
    main()
