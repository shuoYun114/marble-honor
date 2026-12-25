"""Place the A3.3 compatibility declarations inside the Honor system_ext mapping."""
import hashlib
from io import BytesIO
from pathlib import Path
import re
import tarfile

ROOT = Path(__file__).resolve().parent
MAPPING = 'etc/selinux/mapping/32.0.cil'


def main():
    fragment = (ROOT / 'policy-bridge/triage/boot-declarations.cil').read_bytes()
    lines = fragment.splitlines()
    if len(lines) != 201 or len(set(lines)) != len(lines) or not all(re.fullmatch(rb'\(type(?:attribute)? [a-zA-Z0-9_-]+\)', line) for line in lines):
        raise ValueError('Unexpected A3.3 declaration fragment')
    directory = ROOT / 'work/slim/bridge'
    directory.mkdir(exist_ok=True)
    temporary = directory / 'system_ext.tar.partial'
    found = False
    with tarfile.open(ROOT / 'work/bridge/system_ext.tar', 'r|') as source, tarfile.open(temporary, 'w|', format=tarfile.PAX_FORMAT) as target:
        for node in source:
            stream = source.extractfile(node) if node.isfile() else None
            if node.name.removeprefix('./') == MAPPING:
                if found or stream is None:
                    raise ValueError('Expected exactly one regular mapping file')
                updated = stream.read().rstrip(b'\n') + b'\n\n; A3.3 framework type declarations referenced by the retained vendor policy.\n' + fragment
                node.size = len(updated)
                node.pax_headers.pop('size', None)
                stream = BytesIO(updated)
                found = True
            target.addfile(node, stream)
    if not found:
        raise ValueError('Mapping missing from Honor system_ext')
    temporary.replace(directory / 'system_ext.tar')
    print(f'Added {len(lines)} declarations, fragment SHA-256 {hashlib.sha256(fragment).hexdigest()}')


if __name__ == '__main__':
    main()
