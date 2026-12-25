"""Remove the global Tango ELF registration so the host kernel handles ARM32."""
import io
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parent
PATCH = 'etc/init/tango-binfmt.rc'
TARGET = ROOT / 'work/dsu/r5'


def main():
    pending = TARGET / 'system_ext.tar.partial'
    edited = False
    with tarfile.open(ROOT/'work/slim/bridge/system_ext.tar', 'r|') as source:
        with tarfile.open(pending, 'w|', format=tarfile.PAX_FORMAT) as result:
            for item in source:
                data = source.extractfile(item) if item.isfile() else None
                if item.name.removeprefix('./') == PATCH:
                    if edited or data is None:
                        raise ValueError('Unexpected Tango init entry')
                    original = data.read()
                    boundary = b'service zygote_lazy '
                    start, separator, rest = original.partition(boundary)
                    if not separator or not start.startswith(b'on early-init\n') or start.count(b'/proc/sys/fs/binfmt_misc/register') != 1:
                        raise ValueError('Unexpected Tango init configuration')
                    new = b'# ARM32 vendor executables use the marble kernel compat ABI.\n\n' + separator + rest
                    item.size = len(new)
                    item.pax_headers.pop('size', None)
                    data = io.BytesIO(new)
                    edited = True
                result.addfile(item, data)
    if not edited:
        raise ValueError('Tango init entry not found')
    pending.replace(TARGET/'system_ext.tar')


if __name__ == '__main__':
    main()
