"""r55 双击下发使用独立串行任务，慢 HAL 期间合并等待请求。"""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_touch as base
from marble_touch import STUBS, JADX, TOOLS
from marble_brightness_owner import PATH, TARGET as SOURCE, DEX_TARGET as DEX
from r46_jar import replace_stored_dex
from stage_r45_system import _check_source

HERE = Path(__file__).resolve().parent / 'touch-serial'
DEX_TARGET = 'f5f11d80e96bac704e70c50dfbf39159d45d20b53913ef97813899e1b61c02d2'
TARGET = 'e343f9bfe71efe79550047e677581b94447593d1c3af5c94017d30ec53328128'
HELPER = '316ab6e44a51d5b8336e45aa3ee77ae7d9a4b37110042338bb04af93c57334c3'
PINS = {
    HERE / 'MarbleTouch.java': '85f1e9c6c4a4bc514c1bfbfe1411897ba23efc96b4beab10de3e23fa1469b371',
    HERE / 'SerialPatch.java': '1bd571308b41ba3ce1c93906b511291493757b3c4dcde916dd05c54f6b3fc454',
    **{p: base.PINS[p] for p in (JADX, TOOLS / 'CheckTouch.java', base.HERE / 'MergeTouch.java')},
}


@lru_cache(maxsize=1)
def rewrite(data):
    _check_source(data, DEX, 'r55 手势 DEX')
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
                        base.HERE / 'MergeTouch.java', HERE / 'SerialPatch.java'], check=True)
        java = ['java', '-Xmx1g', '-cp', f'{JADX}:{root}']
        subprocess.run([*java, 'SerialPatch', before, helper, after], check=True)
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
