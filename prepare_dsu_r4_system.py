"""Replace services-magic.jar in the slim PAX archive and omit its stale ART artifacts."""
import io
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parent
WORK = ROOT / 'work/dsu/r4'
JAR = 'system/framework/services-magic.jar'
STALE = {
    'system/framework/services-magic.jar.fsv_meta',
    'system/framework/services-magic.jar.prof',
    'system/framework/oat/arm64/services-magic.art',
    'system/framework/oat/arm64/services-magic.odex',
    'system/framework/oat/arm64/services-magic.vdex',
}


def main():
    expected = (WORK / 'services-magic.jar').read_bytes()
    patched = (WORK / 'services-magic.patched.jar').read_bytes()
    temporary = WORK / 'system.tar.partial'
    found = set()
    with tarfile.open(ROOT / 'work/slim/system.tar', 'r|', bufsize=4 << 20) as source:
        with tarfile.open(temporary, 'w|', bufsize=4 << 20, format=tarfile.PAX_FORMAT) as target:
            for member in source:
                path = member.name.removeprefix('./')
                if path in STALE:
                    found.add(path)
                    continue
                data = source.extractfile(member) if member.isfile() else None
                if path == JAR:
                    if path in found or data is None or data.read() != expected:
                        raise ValueError('Unexpected source services-magic.jar')
                    found.add(path)
                    member.size = len(patched)
                    member.pax_headers.pop('size', None)
                    data = io.BytesIO(patched)
                target.addfile(member, data)
    if found != STALE | {JAR}:
        raise ValueError(f'Unexpected ART paths {found}')
    temporary.replace(WORK / 'system.tar')
    print('Prepared patched system PAX archive', flush=True)


if __name__ == '__main__':
    main()
