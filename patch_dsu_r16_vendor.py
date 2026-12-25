"""Remove four init writes to cgroup paths absent in the marble DSU."""
import hashlib
from pathlib import Path
import re
import shutil

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'work/dsu/r3/vendor.img'
OUTPUT = ROOT / 'work/dsu/r16/vendor.img'
SOURCE_SHA256 = 'd959ab5a2a3c36874d9f161cadf8a6c9221198b35a66e29c873267887f3a9fb4'
# Inline, uncompressed EROFS extents reported by dump.erofs for this source hash.
FILES = {
    'etc/init/android.hardware.audio.service_64.rc': (472709040, 2074, b'/dev/stune/foreground/tasks'),
    'etc/init/vendor.qti.hardware.AGMIPC@1.0-service.rc': (472815472, 2010, b'/dev/stune/foreground/tasks'),
    'etc/init/android.hardware.media.omx@1.0-service.rc': (
        448687696, 272, b'/dev/memcg/camera/media/codec/codec/cgroup.procs'),
    'etc/init/vendor.qti.camera.provider@2.7-service_64.rc': (
        449100272, 1109, b'/dev/memcg/camera/provider/cgroup.procs'),
}


def adjust(data, obsolete_path):
    lines = data.splitlines(keepends=True)
    matched = []
    for i, line in enumerate(lines):
        ending = line[len(line.rstrip(b'\r\n')):]
        directive = line.rstrip(b'\r\n')
        tokens = directive.split()
        if not tokens or tokens[0] != b'writepid' or obsolete_path not in tokens[1:]:
            continue
        if tokens.count(obsolete_path) != 1:
            raise ValueError('Unexpected repeated cgroup target')
        rest = [token for token in tokens[1:] if token != obsolete_path]
        whitespace = re.match(rb'^\s*', directive).group()
        if rest:
            replacement = whitespace + b'writepid ' + b' '.join(rest)
        else:
            replacement = whitespace + b'# Legacy cgroup path omitted'
        if len(replacement) > len(directive):
            raise ValueError('Replacement exceeds original extent')
        lines[i] = replacement.ljust(len(directive)) + ending
        matched.append(i)
    if len(matched) != 1:
        raise ValueError(f'Expected one writepid target: {obsolete_path!r}')
    return b''.join(lines)


def main():
    OUTPUT.parent.mkdir(exist_ok=True)
    temporary = OUTPUT.with_suffix('.extent.partial')
    with SOURCE.open('rb') as original:
        if hashlib.file_digest(original, 'sha256').hexdigest() != SOURCE_SHA256:
            raise ValueError('Unexpected source vendor image')
        patches = []
        for path, (offset, length, target) in FILES.items():
            original.seek(offset)
            data = original.read(length)
            if len(data) != length or b'\0' in data:
                raise ValueError(f'Expected an inline init file: {path}')
            patched = adjust(data, target)
            if len(patched) != length:
                raise ValueError(f'Extent size changed for {path}')
            patches.append((offset, patched))
        original.seek(0)
        with temporary.open('wb') as image:
            shutil.copyfileobj(original, image, 8 << 20)
            for offset, data in patches:
                image.seek(offset)
                image.write(data)
    temporary.replace(OUTPUT)
    print(f'Adjusted {len(patches)} init files in {OUTPUT.name}')


if __name__ == '__main__':
    main()
