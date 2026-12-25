"""在系统用户启动完成后重新读取前台用户的双击开关。"""

from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from r46_jar import replace_stored_dex
from r47_doubletap import ASSEMBLER, INPUTS, JADX, PATH, TARGET as SOURCE
from stage_r45_system import _check_source

HERE = Path(__file__).resolve().parent / 'doubletap-r49'
PATCHES = {
    HERE / 'Register.smali': '679d8ae76b0a5f7a0065cff573e5b0e6b17788e367c7392c7d942beacc70a3c7',
    HERE / 'Receiver.smali': '4a34f4cb83d37667a45553dc953bcb40c6d23f574662edaad8c78b9c1b02f83e',
}
TARGET = 'cd7178d16fecf7c331eb68477a038fe2671869452acb52acb8650d29c9032ac3'


@lru_cache(maxsize=1)
def _rewrite(dex):
    for path in (JADX, ASSEMBLER):
        _check_source(path.read_bytes(), INPUTS[path], str(path))
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = root / 'original.dex'
        src.write_bytes(dex)
        for path, digest in PATCHES.items():
            _check_source(path.read_bytes(), digest, str(path))
            dst = root / (path.stem + '.dex')
            subprocess.run(['java', '-Xmx1g', '-cp', JADX, ASSEMBLER, path, root / 'patch.dex',
                            src, dst], check=True)
            src = dst
        subprocess.run(['dexdump', '-c', src], check=True, capture_output=True)
        return src.read_bytes()


def patch(content):
    _check_source(content, SOURCE, PATH)
    result = replace_stored_dex(content, 'classes.dex', _rewrite)
    _check_source(result, TARGET, PATH)
    return result
