"""在 r53 手势框架中保留重试额度并复核前台用户，仅替换 MarbleTouch.run。"""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_touch as base
from marble_touch import PATH, TARGET as SOURCE, DEX_TARGET as DEX, STUBS, JADX, TOOLS
from r46_jar import replace_stored_dex
from stage_r45_system import _check_source

HERE = Path(__file__).resolve().parent / 'touch-guard'
DEX_TARGET = '1d9481b20a5f99825ba56e7b518db818103ae8d5a163953db3488b4460838aa6'
TARGET = '8e9968a81b2212151ccb14ba5848710b8105ae51030ee9d58d2d054ecc9eb55a'
HELPER = 'c9435052c4b96cd3870fd994b56101c5a7d95c04c2737a808ebebc9973f430cd'
PINS = {
    HERE / 'MarbleTouch.java': 'c96c86993f1c4f493fe85f45d61c8f182976230ca419ee809cd7c33b1c70d4ef',
    HERE / 'GuardPatch.java': '8f9bc5810df4a60d7ff79f0835d95195033175923e81ca5c5234b7ca5bf5b0ea',
    **{p: base.PINS[p] for p in (JADX, TOOLS / 'CheckTouch.java', base.HERE / 'MergeTouch.java')},
}


@lru_cache(maxsize=1)
def rewrite(data):
    _check_source(data, DEX, 'r53 手势 DEX')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, helper, after = [root / name for name in ('old.dex', 'classes.dex', 'new.dex')]
        before.write_bytes(data)
        subprocess.run(['javac', '--release', '11', '-g:none', '-d', root,
                        HERE / 'MarbleTouch.java', *STUBS], check=True)
        subprocess.run(['d8', '--min-api', '28', '--release', '--output', root,
                        root / 'com/android/server/policy/MarbleTouch.class'], check=True)
        _check_source(helper.read_bytes(), HELPER, '双击重试类')
        subprocess.run(['javac', '-cp', JADX, '-d', root, TOOLS / 'CheckTouch.java',
                        base.HERE / 'MergeTouch.java', HERE / 'GuardPatch.java'], check=True)
        java = ['java', '-Xmx1g', '-cp', f'{JADX}:{root}']
        subprocess.run([*java, 'GuardPatch', before, helper, after], check=True)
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
