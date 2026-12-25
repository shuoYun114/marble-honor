"""仅替换 r46 头像任务的续跑判定，叠加到 r47 电池补丁之后。"""
from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from r46_avatar import DEX_AFTER, DEX_TOOLS, JADX, PATH, PINS, TOOLS
from r46_jar import replace_stored_dex
from stage_r45_system import _check_source
from stage_r47_system import patch_battery

HERE = Path(__file__).resolve().parent / 'avatar-r47'
TARGET = 'd7682dcc8a4e16808196b8807daceb1a39071ed8330b463806266ea89c984de4'
DEX_TARGET = 'edf73ef9ffd4c78087b83417380342f07eab3fe215c9566f94635caeca64a042'
SOURCES = {
    HERE / 'JobServiceContext.java': 'a1721bcf16bf4aec558f3b4c31206b3707666ce3b5a3ecdd6f900095bb4e16cf',
    HERE / 'SystemClock.java': 'fa599ab4d6a3b50e79d22a87eec04a44bde3cba141f51ba5bd4d44e1fb36dd9b',
    HERE / 'WindowPatch.java': '9bf70dcc6bc83bab423f2c9af38b7233a9c9bbbbdff9405c191e1c3392e7117a',
}


@lru_cache(maxsize=1)
def _rewrite(dex):
    _check_source(dex, DEX_AFTER, 'r46 classes2.dex')
    stubs = [p for p in PINS if p.parent == TOOLS / 'stubs']
    checker = DEX_TOOLS / 'CheckTouch.java'
    for path in [JADX, checker, *stubs, *SOURCES]:
        _check_source(path.read_bytes(), (SOURCES if path in SOURCES else PINS)[path], str(path))
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        src, dst, helper = root / 'before.dex', root / 'after.dex', root / 'helper'
        src.write_bytes(dex)
        helper.mkdir()
        subprocess.run(['javac', '--release', '11', '-g:none', '-d', root,
                        HERE / 'JobServiceContext.java', HERE / 'SystemClock.java', *stubs], check=True)
        classes = sorted((root / 'com/android/server/job').glob('JobServiceContext*.class'))
        subprocess.run(['d8', '--min-api', '28', '--release', '--output', helper, *classes], check=True)
        subprocess.run(['javac', '-cp', JADX, '-d', root, checker, HERE / 'WindowPatch.java'], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'WindowPatch',
                        src, helper / 'classes.dex', dst], check=True)
        subprocess.run(['dexdump', '-c', dst], check=True)
        result = dst.read_bytes()
        _check_source(result, DEX_TARGET, 'r47 头像任务 classes2.dex')
        return result


def patch(content):
    result = replace_stored_dex(patch_battery(content), 'classes2.dex', _rewrite)
    _check_source(result, TARGET, PATH)
    return result
