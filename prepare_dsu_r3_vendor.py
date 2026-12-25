"""Generate the r3 vendor PAX archive with only the selected Zygote changed."""
import io
import sys
import tarfile


def patch(source, destination):
    patched = False
    with tarfile.open(fileobj=source, mode='r|', bufsize=1 << 20) as incoming:
        with tarfile.open(fileobj=destination, mode='w|', bufsize=1 << 20, format=tarfile.PAX_FORMAT) as outgoing:
            for member in incoming:
                data = incoming.extractfile(member) if member.isfile() else None
                if member.name.removeprefix('./') == 'build.prop':
                    if data is None or patched:
                        raise ValueError('Expected one regular vendor build.prop')
                    content = data.read()
                    lines = content.splitlines(keepends=True)
                    expected = b'ro.zygote=zygote64_32'
                    if sum(line.rstrip(b'\r\n') == expected for line in lines) != 1:
                        raise ValueError('Unexpected base Zygote setting')
                    content = b''.join(
                        line.replace(expected, b'ro.zygote=zygote64', 1)
                        if line.rstrip(b'\r\n') == expected else line for line in lines
                    )
                    data = io.BytesIO(content)
                    member.size = len(content)
                    member.pax_headers.pop('size', None)
                    patched = True
                outgoing.addfile(member, data)
            if not patched:
                raise ValueError('Missing vendor build.prop')


if __name__ == '__main__':
    patch(sys.stdin.buffer, sys.stdout.buffer)
