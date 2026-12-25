"""r58 后台冻结候选。仅在控制器调用抛异常后回读来源位，不改正常路径。"""
from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_freezer_serial as base
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source

PATH, TREE = base.PATH, base.TREE
SOURCE, TREE_SOURCE, DEX_SOURCE = base.TARGET, base.TREE_TARGET, base.DEX_TARGET
TARGET = 'd4c2f6261d08e983b1eed881e87c805c0eaeb8fb0e3c0bc53d8830e21fa9a04f'
TREE_TARGET = '30726439dfc96aa716e8a123877b3c83d1fcd41ff4b5099a760bf512d6865146'
DEX_TARGET = '5d52aa227022b44f85b14c5162bc4e6bd359e97c4cfe572de3c12f5bc2c0bfe7'
PATCH = base.PATCH.with_name('CommitPatch.java')
JADX = base.tools.JADX
PINS = {
    **{p: base.PINS[p] for p in (JADX, *base.COMMON)},
    PATCH: '82b016532a4010512d369d0ef2b8c5a9be996bbe48fccd863023ffd5105d5911',
}


@lru_cache(maxsize=1)
def rewrite(data):
    _check_source(data, DEX_SOURCE, 'r58 services 主 DEX')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, after = root / 'before.dex', root / 'after.dex'
        before.write_bytes(data)
        subprocess.run(['javac', '-cp', JADX, '-d', root, *base.COMMON, PATCH], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'CommitPatch', before, after], check=True)
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
    _check_source(result, DEX_TARGET, '冻结异常恢复 DEX')
    return result


def patch(data):
    _check_source(data, SOURCE, PATH)
    for path, digest in PINS.items():
        _check_source(path.read_bytes(), digest, str(path))
    jar = replace_stored_dex(data, 'classes.dex', rewrite)
    _check_source(jar, TARGET, PATH)
    return jar


def patch_tree(data, jar):
    _check_source(data, TREE_SOURCE, TREE)
    _check_source(jar, SOURCE, PATH)
    if metadata(jar) != data:
        raise ValueError('r58 服务框架与校验树不一致')
    tree = metadata(patch(jar))
    _check_source(tree, TREE_TARGET, TREE)
    return tree
