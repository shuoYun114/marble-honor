"""给 r53 触控修复后的自动亮度消息绑定用户及本次切换独立的帧缓存。"""
from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_touch_guard as guard
from r46_doubletap import JADX, TOOLS
from r46_jar import replace_stored_dex
from stage_r45_system import _check_source

PATH = guard.PATH
SOURCE = guard.TARGET
DEX = guard.DEX_TARGET
TARGET = 'fc5fe585a3ac83989c71e956ff7aac8d99615c3bf274ade24488b5f42cb37c50'
DEX_TARGET = '646d19975baa0aaaabd7e798380a9a1e905fbc887811de6ebd451d3c8ad5987b'
HELPER = 'fa159bd90bf30075552a0b83d40740525a1327a3c66da4fb1fdaa5250e9c15ab'
HERE = Path(__file__).resolve().parent / 'brightness-owner'
MERGE = guard.base.HERE / 'MergeTouch.java'
PINS = {
    HERE / 'MarbleBrightnessOwner.smali': '3e21f160811772359d37c1f96616d87e3eff9b39af75d9c65719ce56ec5732ea',
    HERE / 'OwnerPatch.java': 'ccd7b5cafc482f1652605e2e7c3f49218da8354bbdc45fdc7936716c769864b6',
    **{p: guard.PINS[p] for p in (JADX, TOOLS / 'CheckTouch.java', MERGE)},
}


@lru_cache(maxsize=1)
def rewrite(data):
    _check_source(data, DEX, '触控修复后 classes.dex')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, after = root / 'before.dex', root / 'after.dex'
        before.write_bytes(data)
        subprocess.run(['javac', '-cp', JADX, '-d', root, TOOLS / 'CheckTouch.java',
                        MERGE, HERE / 'OwnerPatch.java'], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'OwnerPatch', before,
                        HERE / 'MarbleBrightnessOwner.smali', after], check=True)
        _check_source((root / 'owner.dex').read_bytes(), HELPER, '亮度归属辅助 DEX')
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
        _check_source(result, DEX_TARGET, '亮度归属 classes.dex')
        return result


def patch(data):
    _check_source(data, SOURCE, PATH)
    for path, digest in PINS.items():
        _check_source(path.read_bytes(), digest, str(path))
    result = replace_stored_dex(data, 'classes.dex', rewrite)
    _check_source(result, TARGET, PATH)
    return result
