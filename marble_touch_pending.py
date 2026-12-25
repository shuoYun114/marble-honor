"""r58 双击亮屏独立候选。只替换 services-magic.jar 主 DEX 的 MarbleTouch。"""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_radio_binding as tools
import marble_touch_serial as serial
from marble_touch_serial import PATH, TARGET as SOURCE, DEX_TARGET as DEX, JADX, STUBS
from r46_jar import replace_stored_dex
from stage_r45_system import _check_source

HERE = Path(__file__).resolve().parent / 'touch-pending'
IMAGE = HERE.parent / 'linux-dsu/r58-background-trial/system.img'
HELPER = '17f172c1edfe85f797a28dbd6f76ead7de236cd7d6c5bbdb18d4221698050b85'
DEX_TARGET = 'bfe4fe466ed5ccb6ac65038a5b2750b07d1019c15e18ecb1207aa06935570b80'
TARGET = '6b5c5f5139efac3f0f80c1ca6f6947cf519997038dba17f734c831d486ef0f30'
PINS = {
    **serial.PINS,
    tools.OUTGOING: tools.PINS[tools.OUTGOING],
    HERE / 'MarbleTouch.java': '4a6d9708300005a7f96577fb25bbe726aff3f71fc2990c06c039cefae50dd203',
    HERE / 'PendingPatch.java': '9c5538493c55c6f0aececb0c653aae414241d5809d8a87ddc3e619abcce6f858',
}


def _compile(root, source, output, digest):
    subprocess.run(['javac', '--release', '11', '-g:none', '-d', root,
                    source / 'MarbleTouch.java', *STUBS], check=True)
    subprocess.run(['d8', '--min-api', '28', '--release', '--output', root,
                    root / 'com/android/server/policy/MarbleTouch.class'], check=True)
    (root / 'classes.dex').rename(output)
    _check_source(output.read_bytes(), digest, str(source / 'MarbleTouch.java'))


@lru_cache(maxsize=1)
def rewrite(data):
    _check_source(data, DEX, 'r58 手势主 DEX')
    with TemporaryDirectory(dir=HERE) as tmp:
        root = Path(tmp)
        before, old, new, after = (root / name for name in ('before.dex', 'old.dex', 'new.dex', 'after.dex'))
        before.write_bytes(data)
        _compile(root, serial.HERE, old, serial.HELPER)
        _compile(root, HERE, new, HELPER)
        subprocess.run(['javac', '-cp', JADX, '-d', root, serial.TOOLS / 'CheckTouch.java',
                        serial.base.HERE / 'MergeTouch.java', serial.HERE / 'SerialPatch.java',
                        tools.OUTGOING, HERE / 'PendingPatch.java'], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'PendingPatch',
                        before, old, new, after], check=True)
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
    _check_source(result, DEX_TARGET, '双击候选主 DEX')
    return result


def patch(data):
    _check_source(data, SOURCE, PATH)
    for path, digest in PINS.items():
        _check_source(path.read_bytes(), digest, str(path))
    manifest = ''.join(f'{sha256(p.read_bytes()).hexdigest()}  touch-recovery/stubs/{p.name}\n' for p in STUBS)
    _check_source(manifest.encode(), 'ed1188f2d5665e61267e0dd5d35eb95b93a3572d8c50eab20d0ca03f11aa112c', '编译桩')
    jar = replace_stored_dex(data, 'classes.dex', rewrite)
    _check_source(jar, TARGET, PATH)
    return jar
