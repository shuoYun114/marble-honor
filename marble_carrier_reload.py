"""r56 在更新策略广播的逐槽重查前作废上次特殊文件请求。"""
from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_card_lifecycle as base
from marble_card_lifecycle import PATH, TREE, OUTGOING
from r46_doubletap import JADX, TOOLS
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source

HERE = Path(__file__).resolve().parent / 'carrier-reload'
SOURCE, TREE_SOURCE, DEX_SOURCE = base.TARGET, base.TREE_TARGET, base.DEX_TARGET
TARGET = '5fd14020332961458bbdc04add9cd56075c8a04c329d8db5f1cb5d1f6c99b30d'
TREE_TARGET = '7b098eb15bbfd72f1342cff36880fadeacef4a6f4efdb2dbac12623c55a81be6'
DEX_TARGET = 'dc2695c256d50077635fe1aab25b3c7875a013e76e97a636ce4a047ff3c4d194'
COMMON = (OUTGOING, TOOLS / 'CheckTouch.java', base.HERE / 'CardPatch.java')
PINS = {
    **{p: base.PINS[p] for p in (JADX, *COMMON)},
    HERE / 'ReloadPatch.java': '10c8aad06e9240613184f62a9298616a56e42e5a9f93f4e41587738509ab9ba7',
    HERE / 'Manager.smali': '371fa759a0da37eed2a2387e8e287d271d7f5dff1854a20fcda7ab627c8bd6c6',
    HERE / 'Record.smali': 'c1ee85201832e08842a908a96f30548a546dc8a8ea50bbe010ef96370776001a',
}


@lru_cache(maxsize=1)
def _rewrite(data):
    _check_source(data, DEX_SOURCE, 'r56 电话扩展 DEX')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, after = root / 'before.dex', root / 'after.dex'
        before.write_bytes(data)
        subprocess.run(['javac', f'-J-Djava.io.tmpdir={root}', '-cp', JADX, '-d', root,
                        *COMMON, HERE / 'ReloadPatch.java'], check=True)
        subprocess.run(['java', f'-Djava.io.tmpdir={root}', '-Xmx1g', '-cp', f'{JADX}:{root}',
                        'ReloadPatch', before, after, root / 'helpers.dex',
                        HERE / 'Manager.smali', HERE / 'Record.smali'], check=True)
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
    _check_source(result, DEX_TARGET, '策略重查 DEX')
    return result


def patch(data):
    _check_source(data, SOURCE, PATH)
    for path, digest in PINS.items():
        _check_source(path.read_bytes(), digest, str(path))
    result = replace_stored_dex(data, 'classes.dex', _rewrite)
    _check_source(result, TARGET, PATH)
    return result


def patch_tree(data, jar):
    _check_source(data, TREE_SOURCE, TREE)
    if metadata(jar) != data:
        raise ValueError('r56 电话扩展框架与校验树不一致')
    result = metadata(patch(jar))
    _check_source(result, TREE_TARGET, TREE)
    return result
