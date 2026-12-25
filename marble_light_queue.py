"""r53 主服务框架亮度入口，串行提交采样、恢复及切换用户操作。"""
from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_avatar as avatar
import marble_freezer_recovery as base
from marble_brightness_owner import HERE, JADX, TOOLS, PINS as LIGHT_PINS
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source
from stage_r50_system import PATH as TREE

PATH, SOURCE = base.PATH, base.TARGET
DEX_TARGET = '8520097cbf612768c3d48496eb04d16e3a5b8682a049ca4d3893e53b0e22e043'
TARGET = '7c70f6c60f13a2c245b759edd0012ed9ff04faca6cea19d556de37fe3c841771'
TREE_TARGET = '858cc6d0b08088ff919b4dbcf9488af0a956a21cb2c631f2a9ea5e6b7db32bae'
HELPER = '22aa3502422e2d92eb0b3f6e7b5271fa6eb95944dd57c3962e8b914567b33736'
PINS = {
    HERE / 'MarbleLightQueue.smali': '1fd31fa7587c5db68f4f17c13510a8560ee3120d9dad9937763710f469a8a8df',
    HERE / 'QueuePatch.java': '26835c55d21467964d45e7ecd816eca4fa64ffc0202835ad22b72ae6aa345a3c',
    **{p: LIGHT_PINS[p] for p in (JADX, TOOLS / 'CheckTouch.java')},
}


@lru_cache(maxsize=1)
def rewrite(data):
    _check_source(data, avatar.DEX_TARGET, 'r53 classes2.dex')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, helper, after = [root / name for name in ('old.dex', 'queue.dex', 'after.dex')]
        before.write_bytes(data)
        subprocess.run(['javac', '-cp', JADX, '-d', root, TOOLS / 'CheckTouch.java',
                        HERE / 'QueuePatch.java'], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'QueuePatch',
                        HERE / 'MarbleLightQueue.smali', helper, before, after], check=True)
        _check_source(helper.read_bytes(), HELPER, '亮度采样辅助 DEX')
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
        _check_source(result, DEX_TARGET, '亮度采样 classes2.dex')
        return result


def patch(data):
    _check_source(data, SOURCE, PATH)
    for path, digest in PINS.items():
        _check_source(path.read_bytes(), digest, str(path))
    result = replace_stored_dex(data, 'classes2.dex', rewrite)
    _check_source(result, TARGET, PATH)
    return result


def patch_tree(data, jar):
    _check_source(data, base.TREE_TARGET, TREE)
    if metadata(jar) != data:
        raise ValueError('r53 服务框架与校验树不一致')
    result = metadata(patch(jar))
    _check_source(result, TREE_TARGET, TREE)
    return result
