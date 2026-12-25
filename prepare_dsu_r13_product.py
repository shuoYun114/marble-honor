"""Replace the About overlay and bundle the standard Bluetooth chooser in r13."""
import tarfile

from prepare_dsu_r7_product import ROOT, add
from prepare_dsu_r12_product import APK_PATH as ABOUT_PATH

RELEASE = 'r13'
WORK = ROOT / 'work/dsu' / RELEASE
SOURCE = ROOT / 'work/dsu/r12/product.tar'
PAIR_DIR = 'app/MarbleBluetoothPair'
PAIR_PATH = f'{PAIR_DIR}/MarbleBluetoothPair.apk'
ASSETS = {
    ABOUT_PATH: WORK / 'about/MarblePortAbout.apk',
    PAIR_PATH: WORK / 'pairing/MarbleBluetoothPair.apk',
}
ADDED_PATHS = [PAIR_DIR, PAIR_PATH]
MODIFIED_PATHS = [ABOUT_PATH]


def main():
    pending = WORK / 'product.tar.partial'
    has_about = False
    has_app_dir = False
    with tarfile.open(SOURCE, 'r|') as before:
        with tarfile.open(pending, 'w|', format=tarfile.PAX_FORMAT) as after:
            for member in before:
                path = member.name.removeprefix('./')
                if path in ADDED_PATHS:
                    raise ValueError(f'Unexpected pre-existing path: {path}')
                if path == 'app' and member.isdir():
                    has_app_dir = True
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
            if not has_about or not has_app_dir:
                raise ValueError('Missing About Phone overlay or product app directory')
            add(after, PAIR_DIR, None, 0)
            pairing = ASSETS[PAIR_PATH]
            with pairing.open('rb') as stream:
                add(after, PAIR_PATH, stream, pairing.stat().st_size)
    pending.replace(WORK / 'product.tar')


if __name__ == '__main__':
    main()
