"""从 r52 构建带有独立超时和进程退出清理的服务框架。"""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_freezer_toggle as base
from marble_freezer_toggle import PATH, SOURCE, JADX, TOOLS
from r46_jar import replace_stored_dex
from stage_r45_system import _check_source

HERE = Path(__file__).resolve().parent / 'freezer-recovery'
STUBS = sorted((HERE / 'stubs').glob('*.java'))
DEX_TARGET = '20008ebf6bc6bcb7c85ed87c603c45be0ab11428d5b74f767941a2efcfc41186'
TARGET = 'fede802b3fcf36a296ac2185d55e7fb06030dd39bf4ddafd8658c06c2f801eb2'
TREE_TARGET = '41051c05c590a3c750ea84b95964c08583fa49faef18ed1ffbf95c577d89fbf1'
HELPER = '8315e579cfc4793d1f03a218ccec424cf83654b3f9aa0ecee728f06db8c5e9da'
PINS = {
    HERE / 'MarblePause.java': '16053e456e908ba4c51284b39ded5fef35f5c870e2cf882b8cf3c70e9abdd01b',
    HERE / 'PausePatch.java': '9bd378d36686ab5d2b3ebf413ebdd3215df0db79ac2a65c1903fcc2f52af3d86',
}


@lru_cache(maxsize=1)
def rewrite(data):
    _check_source(data, base.DEX_TARGET, '冻结开关 DEX')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, after, helper = [root / p for p in ('old.dex', 'new.dex', 'classes.dex')]
        before.write_bytes(data)
        subprocess.run(['javac', '--release', '11', '-g:none', '-d', root, *STUBS, HERE / 'MarblePause.java'], check=True)
        subprocess.run(['d8', '--min-api', '28', '--release', '--output', root,
                        root / 'com/android/server/am/MarblePause.class'], check=True)
        _check_source(helper.read_bytes(), HELPER, '独立恢复类')
        subprocess.run(['javac', '-cp', JADX, '-d', root, TOOLS / 'CheckTouch.java',
                        base.HERE / 'Toggle.java', HERE / 'PausePatch.java'], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'PausePatch', before, helper, after], check=True)
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
        _check_source(result, DEX_TARGET, '异步恢复 DEX')
        return result


def patch(data):
    jar = base.patch(data)
    for path, digest in PINS.items():
        _check_source(path.read_bytes(), digest, str(path))
    manifest = ''.join(f'{sha256(p.read_bytes()).hexdigest()}  freezer-recovery/stubs/{p.name}\n' for p in STUBS)
    _check_source(manifest.encode(), 'c9c6c2ee4a77e19ba341e4c02c936a8e846219c811717f0b7dd1efd174cf59c2', '恢复类编译桩')
    result = replace_stored_dex(jar, 'classes.dex', rewrite)
    _check_source(result, TARGET, PATH)
    return result
