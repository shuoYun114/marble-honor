"""Add the refresh-rate bridge to the verified r9 product tree."""
from io import BytesIO
from pathlib import Path
import tarfile

from prepare_dsu_r7_product import ROOT, add

WORK = ROOT / 'work/dsu/r10'
SOURCE = ROOT / 'work/dsu/r9/product.tar'
APP_DIR = 'priv-app/MarbleRefreshRate'
APK_PATH = APP_DIR + '/MarbleRefreshRate.apk'
APK = WORK / 'refresh/MarbleRefreshRate.apk'
PERMISSION_PATH = 'etc/permissions/privapp-permissions-marble-refresh.xml'
PERMISSION_XML = b'''<?xml version="1.0" encoding="utf-8"?>
<permissions>
    <privapp-permissions package="local.marble.port.refreshrate">
        <permission name="android.permission.WRITE_SECURE_SETTINGS" />
    </privapp-permissions>
</permissions>
'''
ADDED_PATHS = sorted([APP_DIR, APK_PATH, PERMISSION_PATH])


def main():
    pending = WORK / 'product.tar.partial'
    parents = {'priv-app', 'etc/permissions'}
    with tarfile.open(SOURCE, 'r|') as before:
        with tarfile.open(pending, 'w|', format=tarfile.PAX_FORMAT) as after:
            for member in before:
                path = member.name.removeprefix('./')
                if path in ADDED_PATHS:
                    raise ValueError(f'Unexpected pre-existing path: {path}')
                if member.isdir():
                    parents.discard(path)
                after.addfile(member, before.extractfile(member) if member.isfile() else None)
            if parents:
                raise ValueError(f'Missing product directories: {sorted(parents)}')
            add(after, APP_DIR, None, 0)
            with APK.open('rb') as stream:
                add(after, APK_PATH, stream, APK.stat().st_size)
            add(after, PERMISSION_PATH, BytesIO(PERMISSION_XML), len(PERMISSION_XML))
    pending.replace(WORK / 'product.tar')


if __name__ == '__main__':
    main()
