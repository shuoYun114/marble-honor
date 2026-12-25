"""r58 无线电注册、断连和双卡 IMS 启动组合，保留原电话框架所有成员的 hiddenapi 标记。"""
from functools import lru_cache
from hashlib import sha1
from pathlib import Path
from struct import pack_into
import subprocess
from tempfile import TemporaryDirectory
from zlib import adler32

import marble_ims_startup as startup
from marble_phone_metadata import _policies, radio, BLOCKED, TEST_API
from marble_telephony_recovery import COMMON, JADX, PINS as TOOL_PINS
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source

PATH, TREE = radio.PATH, radio.TREE
SOURCE, TREE_SOURCE, DEX_SOURCE = radio.TARGET, radio.TREE_TARGET, startup.DEX_TARGET
TARGET = '28a46625422faf96f38719af3668adde766ac39afcb6554cd60da23fb8ed3e2d'
TREE_TARGET = '68e88690d3b60eb04a4a46c009b0b0b246e41f55413207581eb993c9ab32bc4a'
DEX_TARGET = 'adc3cec4ba6411503cfebded0019b0a4fce7b7f6b27c215131823f55b26b5e09'
PATCH = Path(__file__).resolve().parent / 'radio-binding/DeathPatch.java'
PINS = {
    **{p: TOOL_PINS[p] for p in (JADX, *COMMON)},
    PATCH: '3a8b9b9933590c696b1e0ef4668ba57a7598334eb0bd68afb1e780711c7d7b21',
}


def restore_policies(original, rebuilt):
    classes, members = _policies(original)
    owners, current = _policies(rebuilt)
    overload = (b'Lcom/android/internal/telephony/RIL$BinderServiceDeathRecipient;',
                b'binderDied', b'(Landroid/os/IBinder;)V')
    if current.pop(overload, ())[:2] != (1, BLOCKED):
        raise ValueError('断连回调重载的访问标志或 hiddenapi 不符')
    if owners != classes or members.keys() != current.keys():
        raise ValueError('电话框架类或成员变化')
    result = bytearray(rebuilt)
    for key, (access, flags, pos) in current.items():
        previous, policy, _ = members[key]
        if access != previous or flags != policy & ~TEST_API:
            raise ValueError(f'访问标志或 hiddenapi 变化 {key}')
        result[pos] = policy
    result[12:32] = sha1(result[32:]).digest()
    pack_into('<I', result, 8, adler32(result[12:]))
    return bytes(result)


@lru_cache(maxsize=1)
def rewrite(data):
    _check_source(data, DEX_SOURCE, 'IMS 启动扫描候选 DEX')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, after = root / 'before.dex', root / 'after.dex'
        before.write_bytes(data)
        subprocess.run(['javac', '-cp', JADX, '-d', root, *COMMON, PATCH], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'DeathPatch', before, after], check=True)
        result = restore_policies(data, after.read_bytes())
        _check_source(result, DEX_TARGET, '无线电断连候选 DEX')
        after.write_bytes(result)
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
    return result


def patch(data):
    _check_source(data, SOURCE, PATH)
    for path, digest in PINS.items():
        _check_source(path.read_bytes(), digest, str(path))
    result = replace_stored_dex(startup.patch(data), 'classes.dex', rewrite)
    _check_source(result, TARGET, PATH)
    return result


def patch_tree(data, jar):
    _check_source(data, TREE_SOURCE, TREE)
    _check_source(jar, SOURCE, PATH)
    if metadata(jar) != data:
        raise ValueError('r58 电话框架与校验树不符')
    result = metadata(patch(jar))
    _check_source(result, TREE_TARGET, TREE)
    return result
