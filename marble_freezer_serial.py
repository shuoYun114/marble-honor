"""r57 服务框架的冻结消息按进程标记排期，保留原判定和延迟。"""
from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_freezer_recovery as recovery
import marble_light_queue as base
import marble_radio_binding as tools
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source

PATH, TREE = base.PATH, base.TREE
SOURCE, TREE_SOURCE, DEX_SOURCE = base.TARGET, base.TREE_TARGET, recovery.DEX_TARGET
TARGET = 'b988a971be513ccc91e4eff2be677e1f14dfd681e22a9ac613f4b050d38ee198'
TREE_TARGET = 'c2c449386433c2b174deed0baf848bdbc5012d4631dc0f6555b3a5eb403d3b3d'
DEX_TARGET = 'd09814997ff1a5178fdc9beb6045bbb6bcfdbcb1dae1a07fd0fb044badf55820'
PATCH = Path(__file__).resolve().parent / 'freezer-serial/FreezePatch.java'
COMMON = (tools.OUTGOING, tools.PATCHER, tools.TOOLS / 'CheckTouch.java')
PINS = {
    **{p: tools.PINS[p] for p in (tools.JADX, *COMMON)},
    PATCH: '69b6a08a7a38f7282b47cf259dd3b1b2644b208da8a7318aa3987485600dafc3',
}


@lru_cache(maxsize=1)
def rewrite(data):
    _check_source(data, DEX_SOURCE, 'r57 services 主 DEX')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, after = root / 'before.dex', root / 'after.dex'
        before.write_bytes(data)
        subprocess.run(['javac', '-cp', tools.JADX, '-d', root, *COMMON, PATCH], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{tools.JADX}:{root}', 'FreezePatch', before, after], check=True)
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
    _check_source(result, DEX_TARGET, '冻结消息排期 DEX')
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
    if metadata(jar) != data:
        raise ValueError('r57 服务框架与校验树不一致')
    tree = metadata(patch(jar))
    _check_source(tree, TREE_TARGET, TREE)
    return tree
