"""在 r52 框架上修复运行中切换冻结设置与临时暂停的交错。"""
from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from marble_avatar import PATH, TARGET as SOURCE
from r46_doubletap import INPUTS, JADX, TOOLS
from r46_jar import replace_stored_dex
from stage_r45_system import _check_source

HERE = Path(__file__).resolve().parent / 'freezer-transition'
DEX = '6e53a28d50d602df470bdfb9f9dd6d98ba98fe6036adb9160d4264051a22cd8a'
DEX_TARGET = '0829bb34963ecb4fc181a07a89a7085092f68d61dd993662090379854a008bed'
TARGET = 'cc49ff4910139151e8cc19f7efc0c06b662951fba233a186da3c08b9502363a1'
TREE_TARGET = 'c0503743189d85b13d21c45faa62d17e5400ada2ce231ecaeba1b73ff6f4c9b5'
PINS = {
    HERE / 'Apply.smali': '9201d797634c5294d4235cd92c8c628d22b198b04df27f7b80d02c729a3179ec',
    HERE / 'Toggle.java': 'e0afe02e4df23c94644ba02c867eeccb5cd1bee0ec3ac15a7ca20de43eb74143',
    **{p: INPUTS[p] for p in (JADX, TOOLS / 'CheckTouch.java')},
}


@lru_cache(maxsize=1)
def rewrite(data):
    _check_source(data, DEX, 'r52 主 DEX')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, after = root / 'before.dex', root / 'after.dex'
        before.write_bytes(data)
        subprocess.run(['javac', '-cp', JADX, '-d', root, TOOLS / 'CheckTouch.java',
                        HERE / 'Toggle.java'], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'Toggle',
                        HERE / 'Apply.smali', root / 'body.dex', before, after], check=True)
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
        _check_source(result, DEX_TARGET, '冻结切换 DEX')
        return result


def patch(data):
    _check_source(data, SOURCE, PATH)
    for path, pin in PINS.items():
        _check_source(path.read_bytes(), pin, str(path))
    result = replace_stored_dex(data, 'classes.dex', rewrite)
    _check_source(result, TARGET, PATH)
    return result
