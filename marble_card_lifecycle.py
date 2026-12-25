"""在 r54 沿用的电话扩展副本上验证 SIM 记录及读卡批次归属。"""
from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_special_files as special
from marble_special_files import PATH, SOURCE, TREE
from r46_doubletap import INPUTS, JADX, TOOLS
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source

HERE = Path(__file__).resolve().parent / 'card-lifecycle'
DEX_TARGET = 'd0ecfc456564ed8b2cd0b36d229488a9d287e3441bb2c6a5f815731531eec35e'
TARGET = 'a76aed95f9f878088c39185c75648a8ae87aca0ad21be329c52312b1cf182daa'
TREE_TARGET = '185229cf19b3df5f9dee0144d16c24845b6fc8df49bc3b2d79565fe2a5aa7420'
OUTGOING = Path(__file__).resolve().parent / 'radio-binding/CheckOutgoing.java'
PINS = {
    OUTGOING: 'a29ad9a2ea0cac80cf7f9c079a2d5093c61079974494e201b4f26ea7397f3e7f',
    HERE / 'CardPatch.java': '038de594141ddf66bb6382730c02fcb56533fff43c2d71644d42fc8010452e17',
    HERE / 'Owner.smali': '91d8dd454aae87b3c0b1a461569e742d68076c508632968e506f650e9a061f98',
    HERE / 'Profile.smali': 'df87839266d4ab9ed28ecd616120f5401e131c87ddb725668f238227112825c6',
    HERE / 'Record.smali': 'be3c5b9c8bb156d6981731cd647501e8093c76c62c0372bfe10190a694bb2e8c',
    HERE / 'Requests.smali': 'deac23825895a90db769b7be2be08ea51575446b4ca6f4065f79df781cbd90b4',
    **{p: INPUTS[p] for p in (JADX, TOOLS / 'CheckTouch.java')},
}


@lru_cache(maxsize=1)
def rewrite(data):
    _check_source(data, special.DEX_TARGET, '特殊文件处理 DEX')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, after = root / 'before.dex', root / 'after.dex'
        before.write_bytes(data)
        subprocess.run(['javac', '-cp', JADX, '-d', root, OUTGOING, TOOLS / 'CheckTouch.java',
                        HERE / 'CardPatch.java'], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'CardPatch',
                        HERE / 'Owner.smali', root / 'body.dex', before, after, HERE / 'Record.smali',
                        HERE / 'Profile.smali', HERE / 'Requests.smali'], check=True)
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
        _check_source(result, DEX_TARGET, '换卡处理 DEX')
        return result


def patch(data):
    _check_source(data, SOURCE, PATH)
    for path, pin in PINS.items():
        _check_source(path.read_bytes(), pin, str(path))
    result = replace_stored_dex(special.patch(data), 'classes.dex', rewrite)
    _check_source(result, TARGET, PATH)
    return result


def patch_tree(data, jar):
    _check_source(data, special.base.PINS[TREE], TREE)
    if metadata(jar) != data:
        raise ValueError('r53 电话扩展框架与校验树不一致')
    result = metadata(patch(jar))
    _check_source(result, TREE_TARGET, TREE)
    return result
