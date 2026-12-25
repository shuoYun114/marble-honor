"""独立双击候选。从 r58 或已合入 touch-pending 的实包只替换 MarbleTouch。"""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_touch_pending as pending
from marble_touch_pending import JADX, PATH, STUBS, serial
from r46_jar import replace_stored_dex
from stage_r45_system import _check_source

HERE = Path(__file__).resolve().parent / 'touch-wake'
IMAGE = pending.IMAGE
PENDING_IMAGE = IMAGE.parent.parent / 'radio-touch-ims-preflight/system.img'
BASES = {serial.TARGET: serial, pending.TARGET: pending}
HELPER = '8a60efa62a5f7d2ac47b6f9686816933cc0c479a5fb37bb56cdf9216b4072f65'
DEX_TARGET = '9e9f0d90dd14002accafee9d3a58918bfd4ce42b1f81cd2f7ad40527cf02c5fd'
TARGET = 'e3106ad06239884a94a2e4f3239f8acdcecbe219aa5958d89a1edbd775ccb492'
PINS = {
    **pending.PINS,
    HERE / 'MarbleTouch.java': '8566b395bd1f9353f94964d13a44fde6f09e02c12074f32c299d15a2fb3bdb0d',
}


@lru_cache(maxsize=2)
def rewrite(data, base):
    _check_source(data, base.DEX_TARGET, '手势主 DEX')
    with TemporaryDirectory(dir=HERE) as tmp:
        root = Path(tmp)
        before, old, new, after = (root / name for name in ('before.dex', 'old.dex', 'new.dex', 'after.dex'))
        before.write_bytes(data)
        pending._compile(root, base.HERE, old, base.HELPER)
        pending._compile(root, HERE, new, HELPER)
        # 复用已有的逐类反汇编与基线对照，检查方法和调用参数区。
        subprocess.run(['javac', '-cp', JADX, '-d', root, serial.TOOLS / 'CheckTouch.java',
                        serial.base.HERE / 'MergeTouch.java', serial.HERE / 'SerialPatch.java',
                        pending.tools.OUTGOING, pending.HERE / 'PendingPatch.java'], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'PendingPatch',
                        before, old, new, after], check=True)
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
    _check_source(result, DEX_TARGET, '双击候选主 DEX')
    return result


def patch(data):
    base = BASES.get(sha256(data).hexdigest())
    if base is None:
        raise ValueError(f'{PATH} 不属于 r58 或 touch-pending 基线')
    for path, digest in PINS.items():
        _check_source(path.read_bytes(), digest, str(path))
    manifest = ''.join(f'{sha256(p.read_bytes()).hexdigest()}  touch-recovery/stubs/{p.name}\n' for p in STUBS)
    _check_source(manifest.encode(), 'ed1188f2d5665e61267e0dd5d35eb95b93a3572d8c50eab20d0ca03f11aa112c', '编译桩')
    jar = replace_stored_dex(data, 'classes.dex', lambda dex: rewrite(dex, base))
    _check_source(jar, TARGET, PATH)
    return jar
