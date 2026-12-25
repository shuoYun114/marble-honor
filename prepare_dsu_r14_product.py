"""Bundle r14's scoped first-setup network default migration and About overlay."""
from io import BytesIO
import tarfile

from prepare_dsu_r7_product import ROOT, add
from prepare_dsu_r12_product import APK_PATH as ABOUT_PATH

RELEASE = 'r14'
WORK = ROOT / 'work/dsu' / RELEASE
SOURCE = ROOT / 'work/dsu/r13/product.tar'
APP_DIR = 'priv-app/MarbleCarrierDefaults'
APK_PATH = APP_DIR + '/MarbleCarrierDefaults.apk'
PERMISSION_PATH = 'etc/permissions/privapp-permissions-marble-carrier.xml'
PERMISSION_XML = b'''<?xml version="1.0" encoding="utf-8"?>
<permissions>
    <privapp-permissions package="local.marble.port.carrierdefaults">
        <permission name="android.permission.MODIFY_PHONE_STATE" />
        <permission name="android.permission.READ_PRIVILEGED_PHONE_STATE" />
    </privapp-permissions>
</permissions>
'''
ASSETS = {
    ABOUT_PATH: WORK / 'about/MarblePortAbout.apk',
    APK_PATH: WORK / 'carrier/MarbleCarrierDefaults.apk',
}
ADDED_PATHS = sorted([APP_DIR, APK_PATH, PERMISSION_PATH])
MODIFIED_PATHS = [ABOUT_PATH]


def main():
    pending = WORK / 'product.tar.partial'
    parents = {'priv-app', 'etc/permissions'}
    has_about = False
    with tarfile.open(SOURCE, 'r|') as before:
        with tarfile.open(pending, 'w|', format=tarfile.PAX_FORMAT) as after:
            for member in before:
                path = member.name.removeprefix('./')
                if path in ADDED_PATHS:
                    raise ValueError(f'Unexpected pre-existing path: {path}')
                if member.isdir():
                    parents.discard(path)
                if path == ABOUT_PATH:
                    if has_about or not member.isfile():
                        raise ValueError('Expected exactly one About Phone overlay')
                    about = ASSETS[path]
                    member.size = about.stat().st_size
                    member.pax_headers.pop('size', None)
                    with about.open('rb') as stream:
                        after.addfile(member, stream)
                    has_about = True
                else:
                    after.addfile(member, before.extractfile(member) if member.isfile() else None)
            if parents or not has_about:
                raise ValueError(f'Missing product input. Directories: {sorted(parents)}. About: {has_about}')
            add(after, APP_DIR, None, 0)
            apk = ASSETS[APK_PATH]
            with apk.open('rb') as stream:
                add(after, APK_PATH, stream, apk.stat().st_size)
            add(after, PERMISSION_PATH, BytesIO(PERMISSION_XML), len(PERMISSION_XML))
    pending.replace(WORK / 'product.tar')


if __name__ == '__main__':
    main()
