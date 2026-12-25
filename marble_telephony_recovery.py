"""r56 电话框架的读卡异常收尾与默认 IMS 服务订阅映射补读。"""
from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_radio_binding as radio
from marble_radio_binding import PATH, TREE, JADX, OUTGOING, PATCHER, TOOLS
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source

HERE = Path(__file__).resolve().parent / 'telephony-recovery'
SOURCE, TREE_SOURCE, DEX_SOURCE = radio.TARGET, radio.TREE_TARGET, radio.DEX_TARGET
TARGET = '61d88a6226293ff6d75a781325b2e8722f44debe24fa22f9d891c37f543a78b9'
TREE_TARGET = 'f315153372d2847b584ab4d0fe3b627104806a6de206a6f8be12f0542eb86ac7'
DEX_TARGET = '277f41aed2926046eb9b2b3e90c5f75549d9265926dd4b0826dcc82dca9d2897'
COMMON = (OUTGOING, PATCHER, TOOLS / 'CheckTouch.java')
PINS = {
    **{p: radio.PINS[p] for p in (JADX, *COMMON)},
    HERE / 'ResponsePatch.java': '4d585672b940f5e6ba8d86da9d56e66c3dfb1c4a7762aa1227ef0234f56eb3d5',
    HERE / 'Restore.smali': '0f9e5b89b8672306a96bbb5a17dad6f111832c23ae44e461694c1dc12c4e6845',
}


@lru_cache(maxsize=1)
def rewrite(data):
    _check_source(data, DEX_SOURCE, 'r56 电话框架 DEX')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, after = root / 'before.dex', root / 'after.dex'
        before.write_bytes(data)
        subprocess.run(['javac', '-cp', JADX, '-d', root, *COMMON, HERE / 'ResponsePatch.java'], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'ResponsePatch', before, after,
                        HERE / 'Restore.smali', root / 'helper.dex'], check=True)
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
    _check_source(result, DEX_TARGET, '读卡收尾和 IMS 补读 DEX')
    return result


def patch(data):
    _check_source(data, SOURCE, PATH)
    for path, digest in PINS.items():
        _check_source(path.read_bytes(), digest, str(path))
    result = replace_stored_dex(data, 'classes.dex', rewrite)
    _check_source(result, TARGET, PATH)
    return result


def patch_tree(data, jar):
    _check_source(data, TREE_SOURCE, TREE)
    if metadata(jar) != data:
        raise ValueError('r56 电话框架与校验树不一致')
    tree = metadata(patch(jar))
    _check_source(tree, TREE_TARGET, TREE)
    return tree
