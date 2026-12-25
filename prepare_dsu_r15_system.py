"""Replace the active donor cutout overlay in the verified scheduler image."""
import tarfile
from prepare_dsu_r7_product import ROOT

WORK = ROOT / 'work/dsu/r15'
OVERLAY_PATH = 'product_h/overlay/frameworkResOverlay.apk'
ORIGINAL = ROOT / 'work/dsu/r7/ui/frameworkResOverlay.apk'
PATCHED = WORK / 'display/frameworkResOverlay.apk'
SOURCE = ROOT / 'work/dsu/r11/system.tar'


def main():
    temporary = WORK / 'system.tar.partial'
    replaced = False
    chunk_size = 4 << 20
    with tarfile.open(SOURCE, 'r|', bufsize=chunk_size) as source:
        with tarfile.open(temporary, 'w|', bufsize=chunk_size, copybufsize=chunk_size,
                          format=tarfile.PAX_FORMAT) as target:
            for member in source:
                data = source.extractfile(member) if member.isfile() else None
                if member.name.removeprefix('./') == OVERLAY_PATH:
                    if replaced or data is None or data.read() != ORIGINAL.read_bytes():
                        raise ValueError('Unexpected active framework overlay in source tar')
                    member.size = PATCHED.stat().st_size
                    member.pax_headers.pop('size', None)
                    with PATCHED.open('rb') as apk:
                        target.addfile(member, apk)
                    replaced = True
                else:
                    target.addfile(member, data)
    if not replaced:
        raise ValueError('Missing active framework overlay')
    temporary.replace(WORK / 'system.tar')
    print('Replaced the active donor framework overlay', flush=True)


if __name__ == '__main__':
    main()
