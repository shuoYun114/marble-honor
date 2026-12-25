"""为 r51 的双击下发入口增加有限重试，保留其余手势逻辑。"""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from r46_doubletap import INPUTS, JADX, TOOLS
from r46_jar import replace_stored_dex
from r49_doubletap import PATH, TARGET as SOURCE
from stage_r45_system import _check_source

HERE = Path(__file__).resolve().parent / 'touch-recovery'
STUBS = sorted((HERE / 'stubs').glob('*.java'))
DEX = '2f170b5c1b934326347af0c1cfece1014067096722f393c13d8b87a41e503740'
DEX_TARGET = '41a470cdc4dc3d56cd5bb1e8e01ead24e50013924ccd987a1152f21346436ac1'
TARGET = '1d35392cf98e3f53744048f4d925af5dc4141773e24ddff4285b6aa40d65b393'
HELPER = 'def4f2168b7ce000ef71bae82347eedb9395b3a482ec4b37013586d89e275780'
PINS = {
    HERE / 'MarbleTouch.java': '8c9fe9967f9bfade2f612404067f8ee9cd3ad0be5dd57b8834e983013bc1e637',
    HERE / 'Bridge.smali': '6a247978087d5aa06f4d5a96f53ddf2086fe04c4b7c03e2f157de2f3ecfe31d7',
    HERE / 'MergeTouch.java': '7fc003bed76f02a83a3ecd55895223eb67c8dd03e4ba6c5139b7ad118e272e9e',
    **{p: INPUTS[p] for p in (JADX, TOOLS / 'CheckTouch.java', TOOLS / 'TouchPatch.java')},
}


@lru_cache(maxsize=1)
def rewrite(data):
    _check_source(data, DEX, 'r51 手势 DEX')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, bridge, helper, after = [root / name for name in ('old.dex', 'bridge.dex', 'classes.dex', 'new.dex')]
        before.write_bytes(data)
        subprocess.run(['javac', '--release', '11', '-g:none', '-d', root,
                        HERE / 'MarbleTouch.java', *STUBS], check=True)
        subprocess.run(['d8', '--min-api', '28', '--release', '--output', root,
                        root / 'com/android/server/policy/MarbleTouch.class'], check=True)
        _check_source(helper.read_bytes(), HELPER, '双击重试类')
        subprocess.run(['javac', '-cp', JADX, '-d', root, TOOLS / 'CheckTouch.java',
                        TOOLS / 'TouchPatch.java', HERE / 'MergeTouch.java'], check=True)
        java = ['java', '-Xmx1g', '-cp', f'{JADX}:{root}']
        subprocess.run([*java, 'TouchPatch', HERE / 'Bridge.smali', root / 'patch.dex', before, bridge], check=True)
        subprocess.run([*java, 'MergeTouch', before, bridge, helper, after], check=True)
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
        _check_source(result, DEX_TARGET, '双击恢复 DEX')
        return result


def patch(data):
    _check_source(data, SOURCE, PATH)
    for path, pin in PINS.items():
        _check_source(path.read_bytes(), pin, str(path))
    manifest = ''.join(f'{sha256(p.read_bytes()).hexdigest()}  touch-recovery/stubs/{p.name}\n' for p in STUBS)
    _check_source(manifest.encode(), 'ed1188f2d5665e61267e0dd5d35eb95b93a3572d8c50eab20d0ca03f11aa112c', '编译桩')
    result = replace_stored_dex(data, 'classes.dex', rewrite)
    _check_source(result, TARGET, PATH)
    return result
