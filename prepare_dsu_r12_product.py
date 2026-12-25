"""Add the release's About Phone resource overlay to the r11 product image."""
import tarfile

from prepare_dsu_r7_product import ROOT, add

RELEASE = 'r12'
WORK = ROOT / 'work/dsu' / RELEASE
SOURCE = ROOT / 'work/dsu/r10/product.tar'
APK = WORK / 'about/MarblePortAbout.apk'
APK_PATH = 'overlay/MarblePortAbout.apk'


def main():
    pending = WORK / 'product.tar.partial'
    has_overlay_dir = False
    with tarfile.open(SOURCE, 'r|') as before:
        with tarfile.open(pending, 'w|', format=tarfile.PAX_FORMAT) as after:
            for member in before:
                path = member.name.removeprefix('./')
                if path == APK_PATH:
                    raise ValueError(f'Unexpected pre-existing path: {path}')
                if path == 'overlay' and member.isdir():
                    has_overlay_dir = True
                after.addfile(member, before.extractfile(member) if member.isfile() else None)
            if not has_overlay_dir:
                raise ValueError('Missing product overlay directory')
            with APK.open('rb') as stream:
                add(after, APK_PATH, stream, APK.stat().st_size)
    pending.replace(WORK / 'product.tar')


if __name__ == '__main__':
    main()
