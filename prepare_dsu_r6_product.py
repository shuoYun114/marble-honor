"""Set the DSU framework ABI to match its single 64-bit Zygote."""
import io
import sys
import tarfile

PROPERTY_FILE = 'etc/build.prop'
ABI_PROPERTIES = {
    b'ro.product.cpu.abilist': b'arm64-v8a',
    b'ro.product.cpu.abilist32': b'',
    b'ro.product.cpu.abilist64': b'arm64-v8a',
}


def update_properties(content):
    lines = content.splitlines()
    if any(line.partition(b'=')[0].strip() in ABI_PROPERTIES for line in lines):
        raise ValueError('Unexpected explicit product ABI property')
    suffix = b''.join(key + b'=' + value + b'\n' for key, value in ABI_PROPERTIES.items())
    return content.rstrip(b'\n') + b'\n\n' + suffix


def main():
    patched = False
    with tarfile.open(fileobj=sys.stdin.buffer, mode='r|') as source:
        with tarfile.open(fileobj=sys.stdout.buffer, mode='w|', format=tarfile.PAX_FORMAT) as output:
            for member in source:
                data = source.extractfile(member) if member.isfile() else None
                if member.name.removeprefix('./') == PROPERTY_FILE:
                    if patched or data is None:
                        raise ValueError('Expected one regular product build.prop')
                    updated = update_properties(data.read())
                    member.size = len(updated)
                    member.pax_headers.pop('size', None)
                    data = io.BytesIO(updated)
                    patched = True
                output.addfile(member, data)
    if not patched:
        raise ValueError('Missing product build.prop')


if __name__ == '__main__':
    main()
