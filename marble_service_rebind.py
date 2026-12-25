"""r57 离线候选。只允许当前连接的延迟死亡通知触发强制重绑。"""
from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_radio_binding as radio
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source

PATH = 'system/framework/framework.jar'
TREE = PATH + '.fsv_meta'
SOURCE = '5aeda255e6f0b0f37e38437cda95f3a1cbcc6c762fed780a6929671707e68efe'
TARGET = '256e25c5e5aabe1e68c37ab315775cfe16e209a967f05128ef3257974ec22ad3'
TREE_SOURCE = '201e5b5c8552929d505a5d518852278a2f0b076ec054702f2fad94d78bf40b8d'
TREE_TARGET = '68e8db69373dfe527c0ea9ff796381abc6b24d51e39d8cf9736ffe957b5d3c4d'
DEX_SOURCE = '8faed9c3452fc4bdaf7968b58cf89d3de06f17f8b664e5b2e357d594edebb8f8'
DEX_TARGET = 'c3689dd957537076c10f19ac90ddfe00a11461f66a5c37ab836051f0505cafba'
PATCHER = Path(__file__).resolve().parent / 'service-rebind/RebindPatch.java'
COMMON = (radio.OUTGOING, radio.PATCHER, radio.TOOLS / 'CheckTouch.java')
PINS = {
    **{p: radio.PINS[p] for p in (radio.JADX, *COMMON)},
    PATCHER: 'd1b29ae3537336a5ea682d51cfc47cef9f4ec4d26bb9608618a228820cefb249',
}


@lru_cache(maxsize=1)
def _rewrite(data):
    _check_source(data, DEX_SOURCE, 'r57 framework classes6.dex')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, after = root / 'before.dex', root / 'after.dex'
        before.write_bytes(data)
        subprocess.run(['javac', '-cp', radio.JADX, '-d', root, *COMMON, PATCHER], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{radio.JADX}:{root}',
                        'RebindPatch', before, after], check=True)
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
    _check_source(result, DEX_TARGET, '延迟重绑候选 classes6.dex')
    return result


def patch(data):
    _check_source(data, SOURCE, PATH)
    for path, digest in PINS.items():
        _check_source(path.read_bytes(), digest, str(path))
    result = replace_stored_dex(data, 'classes6.dex', _rewrite)
    _check_source(result, TARGET, PATH)
    return result


def patch_tree(data, jar):
    _check_source(data, TREE_SOURCE, TREE)
    _check_source(jar, SOURCE, PATH)
    if metadata(jar) != data:
        raise ValueError('r57 framework.jar 与原始校验树不一致')
    result = metadata(patch(jar))
    _check_source(result, TREE_TARGET, TREE)
    return result
