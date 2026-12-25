"""Prepare the slim first build from the merged Honor PAX tree. Preserve security xattrs."""
import copy
import hashlib
import json
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parent
REGION_APPS = ('VisionEngine', 'VoiceEngine', 'HnHealthApp', 'HnOffice')
OMIT = {'product_h/region_comm/china/app/' + name for name in REGION_APPS}
FCM = 'system/etc/vintf/compatibility_matrix.6.xml'


def clean_name(name):
    return name.removeprefix('./').removesuffix('/')


def build():
    directory = ROOT / 'work/slim'
    directory.mkdir(exist_ok=True)
    counts = {name: {'files': 0, 'file_bytes': 0} for name in sorted(OMIT)}
    model = None
    matrix = ROOT / 'fcm/overlay' / FCM
    temporary = directory / 'system.tar.partial'
    with tarfile.open(ROOT / 'work/merge/system.tar', 'r|', bufsize=4 << 20) as source, tarfile.open(temporary, 'w|', format=tarfile.PAX_FORMAT, bufsize=4 << 20) as dest:
        for member in source:
            name = clean_name(member.name)
            omitted = next((entry for entry in OMIT if name == entry or name.startswith(entry + '/')), None)
            if omitted:
                if member.isfile():
                    counts[omitted]['files'] += 1
                    counts[omitted]['file_bytes'] += member.size
                continue
            if name == FCM:
                raise ValueError('Level 6 matrix already exists')
            if name == 'system/etc/vintf/compatibility_matrix.7.xml':
                model = copy.copy(member)
            if member.islnk() and any(clean_name(member.linkname).startswith(entry + '/') for entry in OMIT):
                raise ValueError(f'Hardlink targets an excluded file: {name}')
            dest.addfile(member, source.extractfile(member) if member.isfile() else None)
        if model is None or not all(entry['files'] for entry in counts.values()):
            raise ValueError('Unexpected source tree')
        model.name = './' + FCM
        model.size = matrix.stat().st_size
        model.pax_headers = {k:v for k,v in model.pax_headers.items() if k not in ('path','size')}
        with matrix.open('rb') as stream:
            dest.addfile(model, stream)
    temporary.replace(directory / 'system.tar')
    result = {'removed':counts, 'matrix_path':FCM, 'matrix_sha256':hashlib.sha256(matrix.read_bytes()).hexdigest()}
    (directory / 'changes.json').write_text(json.dumps(result, indent=2) + '\n')


if __name__ == '__main__':
    build()
