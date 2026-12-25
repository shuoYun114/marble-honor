"""r54 无线电回调绑定失败时恢复同槽重试资格。保留成功和死亡通知顺序。"""
from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from r46_doubletap import INPUTS, JADX, TOOLS
import r49_sim_retry as sim
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source

PATH, TREE = sim.SIM, sim.SIM + sim.META
SOURCE = sim.TARGET
DEX = 'eadb63d13100772bc91be10b4f8c734fd9e62e69d20552153a6da18928089e36'
DEX_TARGET = 'eee3a7eddcc78d025a6809a26d149bbbd51acbc7129d984be46ac601a7ac4f96'
TARGET = 'e06db1d90968abb4f6a4c34bd9f2aec7dbee4f3d76fb7bf269ac373bc8ccedd8'
TREE_TARGET = '6f9f7e47db9bce7679b7113c1f0cce05bfc30ef9b6501fc201cf4ba5a4880bbe'
PATCHER = Path(__file__).resolve().parent / 'radio-binding/RadioPatch.java'
OUTGOING = Path(__file__).resolve().parent / 'radio-binding/CheckOutgoing.java'
PINS = {
    OUTGOING: 'a29ad9a2ea0cac80cf7f9c079a2d5093c61079974494e201b4f26ea7397f3e7f',
    PATCHER: 'ffbf8f3322997894ab528413c6e6331ce384b3c219b0d44e78213f5c2585e771',
    **{p: INPUTS[p] for p in (JADX, TOOLS / 'CheckTouch.java')},
}


@lru_cache(maxsize=1)
def patch_dex(data):
    _check_source(data, DEX, 'r54 telephony-common classes.dex')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, after = root / 'before.dex', root / 'after.dex'
        before.write_bytes(data)
        subprocess.run(['javac', '-cp', JADX, '-d', root, OUTGOING, TOOLS / 'CheckTouch.java', PATCHER], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'RadioPatch', before, after], check=True)
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
    _check_source(result, DEX_TARGET, 'HIDL 回调候选 DEX')
    return result


def patch(data):
    _check_source(data, SOURCE, PATH)
    for path, pin in PINS.items():
        _check_source(path.read_bytes(), pin, str(path))
    result = replace_stored_dex(data, 'classes.dex', patch_dex)
    _check_source(result, TARGET, PATH)
    return result


def patch_tree(data, jar):
    _check_source(data, sim.TREE, TREE)
    if metadata(jar) != data:
        raise ValueError('r54 无线电框架与校验树不一致')
    result = metadata(patch(jar))
    _check_source(result, TREE_TARGET, TREE)
    return result
