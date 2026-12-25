"""Update the embedded About Phone version in a previously built marble product."""
import argparse
import tarfile

from prepare_dsu_r7_product import ROOT
from prepare_dsu_r12_product import APK_PATH

RELEASE = 'r15'
WORK = ROOT / 'work/dsu' / RELEASE
SOURCE = ROOT / 'work/dsu/r14/product.tar'
APK = WORK / 'about/MarblePortAbout.apk'


def replace_about_overlay(source_tar, work, overlay):
    pending = work / 'product.tar.partial'
    replaced = False
    with tarfile.open(source_tar, 'r|') as source:
        with tarfile.open(pending, 'w|', format=tarfile.PAX_FORMAT) as target:
            for member in source:
                if member.name.removeprefix('./') == APK_PATH:
                    if not member.isfile() or replaced:
                        raise ValueError('Expected one About Phone overlay in source tar')
                    member.size = overlay.stat().st_size
                    member.pax_headers.pop('size', None)
                    with overlay.open('rb') as content:
                        target.addfile(member, content)
                    replaced = True
                else:
                    target.addfile(member, source.extractfile(member) if member.isfile() else None)
    if not replaced:
        raise ValueError('Missing About Phone overlay')
    pending.replace(work / 'product.tar')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release', choices=(RELEASE, 'r16'), default=RELEASE)
    args = parser.parse_args()
    if args.release == RELEASE:
        replace_about_overlay(SOURCE, WORK, APK)
    else:
        work = ROOT / 'work/dsu' / args.release
        replace_about_overlay(WORK / 'product.tar', work, work / 'about/MarblePortAbout.apk')


if __name__ == '__main__':
    main()
