"""供离线合并使用的刷新率与快充显示脚本替换器。"""

from hashlib import sha256
from pathlib import Path


PATH = 'system/bin/marble_refresh_sync.sh'
SOURCE = 'b87cb91534b60a0a48073068fe6dc91711e4744916e994e442ba3f1fc36c90cb'
TARGET = 'a777322a864c69c1a6fce7d75733defa351db98d597565bb97d931b973d21e43'


def _check(data: bytes, expected: str) -> None:
    actual = sha256(data).hexdigest()
    if actual != expected:
        raise ValueError(f'{PATH} SHA-256 {actual} does not match pin {expected}')


def patch(data: bytes) -> bytes:
    """仅接受 r46_power.TARGET 对应的原始字节，同时校验同目录的新脚本。"""
    _check(data, SOURCE)
    result = Path(__file__).with_name('marble_refresh_sync.sh').read_bytes()
    _check(result, TARGET)
    return result
