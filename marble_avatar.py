"""为 r51 的 YOYO 头像下载任务补齐每次执行的上报进度快照。"""
from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import r47_avatar as base
from r46_jar import replace_stored_dex
from stage_r45_system import _check_source


PATH = base.PATH
SOURCE = base.TARGET
DEX_SOURCE = base.DEX_TARGET
DEX_TARGET = '1582cded9c6a68903d21420da2cfd523e5b9e27e425c3a651e78c9f7a64a3e28'
TARGET = '9b2eaff6e1f8a38a7efc1ae94e782e7fc3607cef4b120b08d319f6fc0f02bba9'
HELPER = '82a22d01eeb9a22162018041a1a99050a6ceb2cd7dcbc1010ce02a33192d4b1c'
HERE = Path(__file__).resolve().parent / 'avatar-progress'
STUBS = [p for p in base.PINS if p.parent == base.TOOLS / 'stubs']
CHECKER = base.DEX_TOOLS / 'CheckTouch.java'
CLOCK = base.HERE / 'SystemClock.java'
WINDOW = base.HERE / 'WindowPatch.java'
PINS = {
    **{p: base.PINS[p] for p in [base.JADX, CHECKER, *STUBS]},
    CLOCK: base.SOURCES[CLOCK],
    WINDOW: base.SOURCES[WINDOW],
    HERE / 'JobServiceContext.java': '36d0ac5106db8fd7de5bd400d9bf8f7f42238703522914988361026ad1447b6f',
    HERE / 'ProgressPatch.java': 'fc5a70d42f3b97ecc35c36eb6e3a07811d7caff7fd2889936adc569e5c3c10da',
}


@lru_cache(maxsize=1)
def _rewrite(dex: bytes) -> bytes:
    _check_source(dex, DEX_SOURCE, 'r51 classes2.dex')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        src, helper, dst = root / 'before.dex', root / 'classes.dex', root / 'after.dex'
        src.write_bytes(dex)
        subprocess.run(['javac', '--release', '11', '-g:none', '-d', root,
                        HERE / 'JobServiceContext.java', CLOCK, *STUBS], check=True)
        classes = sorted((root / 'com/android/server/job').glob('JobServiceContext*.class'))
        subprocess.run(['d8', '--min-api', '28', '--release', '--output', root, *classes], check=True)
        _check_source(helper.read_bytes(), HELPER, '头像任务辅助 DEX')
        subprocess.run(['javac', '-cp', base.JADX, '-d', root, CHECKER, WINDOW,
                        HERE / 'ProgressPatch.java'], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{base.JADX}:{root}', 'ProgressPatch',
                        src, helper, dst], check=True)
        subprocess.run(['dexdump', '-c', dst], check=True)
        result = dst.read_bytes()
        _check_source(result, DEX_TARGET, '头像任务 classes2.dex')
        return result


def patch(data: bytes) -> bytes:
    _check_source(data, SOURCE, PATH)
    for path, pin in PINS.items():
        _check_source(path.read_bytes(), pin, str(path))
    result = replace_stored_dex(data, 'classes2.dex', _rewrite)
    _check_source(result, TARGET, PATH)
    return result
