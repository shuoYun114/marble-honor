"""使用本地 JADX 的 dexlib2，将荣耀双击开关接到 marble 的 TouchFeature HAL。"""

from functools import lru_cache
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from r46_jar import replace_stored_dex
from r46_pickup import PATH, SOURCE_SHA256, TARGET as PICKUP_SHA256, patch_pickup
from stage_r45_system import _check_source


TOOLS = Path(__file__).resolve().parent / 'doubletap-r46'
JADX = Path(os.environ.get('MARBLE_JADX_JAR', '/usr/share/java/jadx/lib/jadx-1.5.6-all.jar'))
INPUTS = {
    JADX: '64d790f74a8528b38f622942fabeebb97fe4925057229260907b2f8abc3d7a24',
    TOOLS / 'TouchPatch.java': '591aae8f4ee2bf2842c11f0a907a2caca2460f410da1be14138580b2c909a6b3',
    TOOLS / 'CheckTouch.java': 'dfa75cb465435523f3b07eb8aecd9331df91fec9ee0519550f38e09bd1bca98a',
    TOOLS / 'Touch.smali': 'b7ae1ceaaccacac3045f61bf9060d281307d0bc3282a134c9f46863917d61c14',
}
DEX_BEFORE = '320b1a4c0c730aca1d6a5c15b409d8615ccc378104d4d2a9571b54cf3ff292d4'
DEX_AFTER = '760795f5738916a85ebc8d737b7780580b4003d4ed541021756a4fa019711eef'
TARGET = '6d1e660c98cf47b1e02e81125613c64b7219366ea2d6cca03f9c600c429fe63b'


@lru_cache(maxsize=1)
def _rewrite(dex: bytes) -> bytes:
    _check_source(dex, DEX_BEFORE, 'classes.dex')
    for path, pin in INPUTS.items():
        _check_source(path.read_bytes(), pin, str(path))
    with TemporaryDirectory() as directory:
        src, tmp, dst = (Path(directory) / name for name in ('classes.dex', 'touch.dex', 'result.dex'))
        src.write_bytes(dex)
        java = ['java', '-Xmx1g', '-cp', JADX]
        subprocess.run([*java, TOOLS / 'TouchPatch.java', TOOLS / 'Touch.smali', tmp, src, dst], check=True)
        result = dst.read_bytes()
        _check_source(result, DEX_AFTER, '双击亮屏 classes.dex')
        subprocess.run([*java, TOOLS / 'CheckTouch.java', src, dst], check=True)
        return result


def patch_doubletap(content: bytes) -> bytes:
    before = patch_pickup(content)
    _check_source(before, PICKUP_SHA256, PATH)
    result = replace_stored_dex(before, 'classes.dex', _rewrite)
    _check_source(result, TARGET, PATH)
    return result


PATCHES = {PATH: (SOURCE_SHA256, TARGET, patch_doubletap)}
