"""r47 独立候选：在原有双击观察者里同步当前开关，保留 r46 触控服务调用。"""

from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from r46_doubletap import DEX_AFTER, INPUTS, JADX, PATH, TARGET as SOURCE, TOOLS
from r46_jar import replace_stored_dex
from stage_r45_system import _check_source

HERE = Path(__file__).resolve().parent / 'doubletap-r47'
ASSEMBLER = TOOLS / 'TouchPatch.java'
PATCHES = {
    HERE / 'Sync.smali': 'e6f99f898048acace47bca868a44615520f01117dd79c9b692270f09e8972202',
    HERE / 'Observe.smali': '2bef3b548859fbebc4e6252822ebc4b189795023a5005060a0a75cd54cce9e63',
    HERE / 'Restore.smali': '2027fc556c2bebd59a62596ec2b1a6ace5ff964a429c9fda3bf10864b02bd57d',
}
TARGET = 'ac1a3d5ec83d83421c7fb92b80db3b20987e74b70b3735541b446735acae6b82'


@lru_cache(maxsize=1)
def _rewrite(dex):
    _check_source(dex, DEX_AFTER, 'r46 classes.dex')
    for path in (JADX, ASSEMBLER):
        _check_source(path.read_bytes(), INPUTS[path], str(path))
    with TemporaryDirectory() as d:
        root = Path(d)
        src = root / 'before.dex'
        src.write_bytes(dex)
        for path, pin in PATCHES.items():
            _check_source(path.read_bytes(), pin, str(path))
            dst = root / (path.stem + '.dex')
            subprocess.run(['java', '-Xmx1g', '-cp', JADX, ASSEMBLER, path, root / 'patch.dex',
                            src, dst], check=True)
            src = dst
        return src.read_bytes()


def patch(content):
    _check_source(content, SOURCE, PATH)
    result = replace_stored_dex(content, 'classes.dex', _rewrite)
    _check_source(result, TARGET, PATH)
    return result
