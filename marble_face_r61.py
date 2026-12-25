"""r61 增强版人脸框架适配：路由 27 个 FaceRecognizeManagerImpl 入口，保留全部安全门禁。"""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import marble_radio_binding as radio
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source

ROOT = Path(__file__).resolve().parent
HERE = ROOT / 'face-port-r61'
STUBS = sorted((HERE / 'stubs').glob('*.java'))
PACKAGE = 'hihonor/android/security/facerecognition'
JAR = 'system/framework/framework-magic.jar'
TREE = JAR + '.fsv_meta'
SOURCE = 'f5220bef8d17331a835b55880000e6654902504d6cb2c6f6cd9fba504688cd08'
DEX_SOURCE = '4ea61779b9d1abba17cf2398a1da3c6fef3cb8902fb1f087335462de2cec06c6'
JADX = radio.JADX
COMMON = (radio.OUTGOING, radio.PATCHER, radio.TOOLS / 'CheckTouch.java')
PATCHER = HERE / 'FacePatch.java'

# 由编译与回读实测锁定的 r61 精确摘要
DEX = '356399946d6789ce7588dde4c416503e2313245462eea38465ba41f9fa26d834'
TARGET = 'e5974f919d0a4b446c74cb31a27ae41d824c659f752d3f54133e4c121e1724d3'
TREE_TARGET = 'bb9e66e6ab2c0b4eb34c6fb32798a53fa80b60212bc239ed4650c7d9c3f26906'


def compile_java(root: Path) -> None:
    subprocess.run(['javac', '--release', '11', '-g:none', '-d', root, *STUBS, HERE / 'MarbleFace.java'], check=True)


def compile_dex() -> bytes:
    with TemporaryDirectory(prefix='face-r61-dex-') as tmp:
        root = Path(tmp)
        compile_java(root)
        classes = sorted((root / PACKAGE).glob('MarbleFace*.class'))
        subprocess.run(['d8', '--release', '--min-api', '28', '--classpath', root, '--output', root, *classes], check=True)
        target = root / 'classes.dex'
        subprocess.run(['dexdump', '-c', target], check=True, capture_output=True)
        return target.read_bytes()


def _merge(dex: bytes, helper_dex: bytes) -> bytes:
    _check_source(dex, DEX_SOURCE, 'r59 framework-magic classes2.dex')
    with TemporaryDirectory(prefix='face-r61-patch-') as tmp:
        src, helper, dst = (Path(tmp) / name for name in ('base.dex', 'helper.dex', 'result.dex'))
        src.write_bytes(dex)
        helper.write_bytes(helper_dex)
        subprocess.run(['dexdump', '-c', helper], check=True, capture_output=True)
        subprocess.run(['javac', '-J-XX:-UsePerfData', f'-J-Djava.io.tmpdir={tmp}',
                        '-cp', JADX, '-d', tmp, *COMMON, PATCHER], check=True)
        subprocess.run(['java', '-XX:-UsePerfData', f'-Djava.io.tmpdir={tmp}', '-Xmx1g',
                        '-cp', f'{JADX}:{tmp}', 'FacePatch', src, helper, dst], check=True)
        subprocess.run(['dexdump', '-c', dst], check=True, capture_output=True)
        return dst.read_bytes()


def patch(jar: bytes, helper_dex: bytes) -> bytes:
    _check_source(jar, SOURCE, JAR)
    for path in (JADX, *COMMON):
        _check_source(path.read_bytes(), radio.PINS[path], str(path))
    return replace_stored_dex(jar, 'classes2.dex', lambda dex: _merge(dex, helper_dex))


def apply(tree: Path) -> None:
    source = (tree / JAR).read_bytes()
    _check_source(source, SOURCE, JAR)
    if metadata(source) != (tree / TREE).read_bytes():
        raise ValueError('原人脸框架校验树不一致')
    dex = compile_dex()
    _check_source(dex, DEX, 'MarbleFace r61')
    result = patch(source, dex)
    _check_source(result, TARGET, JAR)
    check = metadata(result)
    _check_source(check, TREE_TARGET, TREE)
    (tree / JAR).write_bytes(result)
    (tree / TREE).write_bytes(check)
