"""合并调用方提供的 MarbleFace DEX，只替换 r59 framework-magic.jar 的 classes2.dex。"""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_radio_binding as radio
from r46_jar import replace_stored_dex
from stage_r45_system import _check_source

ROOT = Path(__file__).resolve().parent
PATH = 'system/framework/framework-magic.jar'
SOURCE = 'f5220bef8d17331a835b55880000e6654902504d6cb2c6f6cd9fba504688cd08'
DEX_SOURCE = '4ea61779b9d1abba17cf2398a1da3c6fef3cb8902fb1f087335462de2cec06c6'
JADX = radio.JADX
COMMON = (radio.OUTGOING, radio.PATCHER, radio.TOOLS / 'CheckTouch.java')
PATCHER = ROOT / 'face-port/FacePatch.java'


def _merge(dex: bytes, helper_dex: bytes) -> bytes:
    _check_source(dex, DEX_SOURCE, 'r59 classes2.dex')
    with TemporaryDirectory(prefix='face-patch-') as tmp:
        src, helper, dst = (Path(tmp) / name for name in ('base.dex', 'helper.dex', 'result.dex'))
        src.write_bytes(dex)
        helper.write_bytes(helper_dex)
        subprocess.run(['dexdump', '-c', helper], check=True, capture_output=True)
        subprocess.run(['javac', '-J-XX:-UsePerfData', f'-J-Djava.io.tmpdir={tmp}',
                        '-cp', JADX, '-d', tmp, *COMMON, PATCHER], check=True)
        subprocess.run(['java', '-XX:-UsePerfData', f'-Djava.io.tmpdir={tmp}', '-Xmx1g',
                        '-cp', f'{JADX}:{tmp}', 'FacePatch', src, helper, dst], check=True)
        subprocess.run(['dexdump', '-c', dst], check=True, capture_output=True)
        return dst.read_bytes()


def patch(jar: bytes, helper_dex: bytes) -> bytes:
    _check_source(jar, SOURCE, PATH)
    for path in (JADX, *COMMON):
        _check_source(path.read_bytes(), radio.PINS[path], str(path))
    return replace_stored_dex(jar, 'classes2.dex', lambda dex: _merge(dex, helper_dex))
