"""IMS 启动扫描的单槽异常隔离，以及供组合候选复用的 DEX 重写检查。"""
from functools import lru_cache
from hashlib import sha1
from pathlib import Path
from struct import pack_into
import subprocess
from tempfile import TemporaryDirectory
from zlib import adler32

from marble_phone_metadata import TEST_API, _policies, radio
from marble_telephony_recovery import COMMON, JADX, PINS as RECOVERY_PINS
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source

ROOT = Path(__file__).resolve().parent
PATCHER = ROOT / 'telephony-recovery/StartupPatch.java'
DEXDUMP = Path('/usr/bin/dexdump')
PATH, TREE = radio.PATH, radio.TREE
SOURCE, TREE_SOURCE, DEX_SOURCE = radio.TARGET, radio.TREE_TARGET, radio.DEX_TARGET
TARGET = 'cdc26ac15141f6a137fe3f3d5f73689199fdc7502bd1d8cf12d58638f9b16d9d'
TREE_TARGET = 'eac1375a0e865f57cbe2abc6338e122561697d9b680a6923acf9b9b07143930a'
DEX_TARGET = '0ad234fba240c0c08316835f3991a66cff8ae7f004a5f63b119e6d6006e40cba'
PINS = {
    **{p: RECOVERY_PINS[p] for p in (JADX, *COMMON)},
    PATCHER: '8696177266e5bb46cba38c6b2490a734ed96c1a45ff0936f076af81ada40b3cc',
    DEXDUMP: '860eac6a099ae2b3f0e39a1c7e43272f8bab48440c19a941e3fc87de099d7bd6',
    ROOT / 'marble_phone_metadata.py': '890916fe59b83ab58310442c88a5d957186e8122cb326ce035c32c0ec0c3f935',
}


def _preserve_policies(before, after):
    # 本地 dexlib2 重写时会丢失 0x20。按原始 r58 成员描述符恢复，拒绝任何其他漂移。
    classes, original = _policies(before)
    rewritten, current = _policies(after)
    if classes != rewritten or original.keys() != current.keys():
        raise ValueError('电话框架类或成员变化')
    result = bytearray(after)
    for key, (access, flags, _) in original.items():
        now, policy, pos = current[key]
        if now != access or policy != (flags & ~TEST_API):
            raise ValueError(f'访问标志或 hiddenapi 其余位变化 {key}')
        result[pos] = flags
    result[12:32] = sha1(result[32:]).digest()
    pack_into('<I', result, 8, adler32(result[12:]))
    return bytes(result)


@lru_cache(maxsize=2)
def rewrite(data, source_pin, target_pin, *, mapping=False):
    _check_source(data, source_pin, 'IMS 电话框架 DEX')
    with TemporaryDirectory(dir=ROOT, prefix='.ims-startup.') as tmp:
        before, after = Path(tmp) / 'before.dex', Path(tmp) / 'after.dex'
        before.write_bytes(data)
        subprocess.run(['javac', '-J-XX:-UsePerfData', f'-J-Djava.io.tmpdir={tmp}',
                        '-cp', JADX, '-d', tmp, *COMMON, PATCHER], check=True)
        subprocess.run(['java', '-XX:-UsePerfData', f'-Djava.io.tmpdir={tmp}', '-Xmx1g',
                        '-cp', f'{JADX}:{tmp}', 'StartupPatch', before, after,
                        *(['--mapping'] if mapping else [])], check=True)
        result = _preserve_policies(data, after.read_bytes())
        _check_source(result, target_pin, 'IMS 启动扫描 DEX')
        after.write_bytes(result)
        subprocess.run([DEXDUMP, '-c', after], check=True, capture_output=True)
    return result


def patch_jar(data, source, target, dex_source, dex_target, *, mapping=False):
    _check_source(data, source, PATH)
    for path, digest in PINS.items():
        _check_source(path.read_bytes(), digest, str(path))
    result = replace_stored_dex(data, 'classes.dex',
                                lambda dex: rewrite(dex, dex_source, dex_target, mapping=mapping))
    _check_source(result, target, PATH)
    return result


def patch(data):
    return patch_jar(data, SOURCE, TARGET, DEX_SOURCE, DEX_TARGET)


def patch_tree(data, jar):
    _check_source(data, TREE_SOURCE, TREE)
    _check_source(jar, SOURCE, PATH)
    if metadata(jar) != data:
        raise ValueError('r58 电话框架与校验树不一致')
    result = metadata(patch(jar))
    _check_source(result, TREE_TARGET, TREE)
    return result
