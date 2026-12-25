"""r61 双击亮屏补丁，保留荣耀手势入口，更新下发类并加入双击事件线程。"""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_touch_pending as pending
import marble_touch_wake as wake
from marble_touch_pending import JADX, PATH, STUBS, serial
from r46_jar import replace_stored_dex
from stage_r45_system import _check_source

HERE = Path(__file__).resolve().parent / 'touch-r61'
LOCAL_STUBS = [HERE / 'Slog.java', *sorted((HERE / 'stubs').glob('*.java'))]
CANDIDATE_STUBS = [p for p in STUBS if p.name not in {s.name for s in LOCAL_STUBS}] + LOCAL_STUBS
R59_SOURCE = wake.TARGET
BASES = {R59_SOURCE: wake, serial.TARGET: serial, pending.TARGET: pending}
HELPER = '467707401e0f04abf9e81b2680003792ff286d8d4faae6049f60d941d64b4c1e'
DEX_TARGET = '206f3c9f380a91eeb6ecd78ca822e4793f242258f90db502ab7b6c3890a48eb8'
TARGET = 'e42244be6ffbee50eccc74bb9eefe9ca6d26334b3fbfad52b2bacbdc09b47015'
PINS = {
    **wake.PINS,
    HERE / 'TouchR61Patch.java': 'cc9cb266c9b66e91dc2e5ca1d4de4932c10c3462c7a11b4e9dc06816a3f0fb45',
    HERE / 'MarbleTouch.java': '1973f577143596653137590530c9e6b83ed6355f65dfaf14c2d6de5eed4141e7',
}


@lru_cache(maxsize=3)
def rewrite(data, base):
    _check_source(data, base.DEX_TARGET, '手势主 DEX')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, old, new, after = (root / name for name in ('before.dex', 'old.dex', 'new.dex', 'after.dex'))
        before.write_bytes(data)
        pending._compile(root, base.HERE, old, base.HELPER)
        subprocess.run(['javac', '--release', '11', '-g:none', '-d', root,
                        HERE / 'MarbleTouch.java', *CANDIDATE_STUBS], check=True)
        subprocess.run(['d8', '--min-api', '28', '--release', '--output', root,
                        root / 'com/android/server/policy/MarbleTouch.class',
                        root / 'com/android/server/policy/MarbleTap.class'], check=True)
        (root / 'classes.dex').rename(new)
        _check_source(new.read_bytes(), HELPER, 'r61 触控类')
        # 复用已有的逐类反汇编与基线对照，检查方法和调用参数区。
        subprocess.run(['javac', '-cp', JADX, '-d', root, serial.TOOLS / 'CheckTouch.java',
                        serial.base.HERE / 'MergeTouch.java', serial.HERE / 'SerialPatch.java',
                        pending.tools.OUTGOING, HERE / 'TouchR61Patch.java'], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'TouchR61Patch',
                        before, old, new, after], check=True)
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
    _check_source(result, DEX_TARGET, 'r61 双击主 DEX')
    return result


def patch(data):
    base = BASES.get(sha256(data).hexdigest())
    if base is None:
        raise ValueError(f'{PATH} 不属于 r59/r61、r58 或 touch-pending 基线')
    for path, digest in PINS.items():
        _check_source(path.read_bytes(), digest, str(path))
    manifest = ''.join(f'{sha256(p.read_bytes()).hexdigest()}  touch-recovery/stubs/{p.name}\n' for p in STUBS)
    _check_source(manifest.encode(), 'ed1188f2d5665e61267e0dd5d35eb95b93a3572d8c50eab20d0ca03f11aa112c', '编译桩')
    local = ''.join(f'{sha256(p.read_bytes()).hexdigest()}  {p.name}\n' for p in LOCAL_STUBS)
    _check_source(local.encode(), '8f9c722367b9b6356b368bf9d66b41dbabdb9a1537821d7233d6d70ec90e2528', '本轮触控编译桩')
    jar = replace_stored_dex(data, 'classes.dex', lambda dex: rewrite(dex, base))
    _check_source(jar, TARGET, PATH)
    return jar


def apply(tree: Path) -> None:
    jar = tree / PATH
    jar.write_bytes(patch(jar.read_bytes()))
