"""只编入荣耀设置和锁屏的 FaceManager 适配类。构建桩不进入框架。"""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from r47_sim import metadata
from stage_r45_system import _check_source

HERE = Path(__file__).resolve().with_name('face-port')
STUBS = sorted((HERE / 'stubs').glob('*.java'))
PACKAGE = 'hihonor/android/security/facerecognition'
JAR = 'system/framework/framework-magic.jar'
TREE = JAR + '.fsv_meta'
SOURCE = 'f5220bef8d17331a835b55880000e6654902504d6cb2c6f6cd9fba504688cd08'


TARGET = 'cabe79ba157537aa046dd54d4571094d46f43787bbcd5a7afad579d17841dd8a'
TREE_TARGET = 'cd35a8a92d7d9930b8918adacbeb1b18add749addb30c1884fde4a3187f0e848'
DEX = '257e77fc06d01f2314efa2aa7722e296880aea17db24e5108ac334dc98d6dc20'


def compile_java(root):
    subprocess.run(['javac', '--release', '11', '-g:none', '-d', root, *STUBS, HERE / 'MarbleFace.java'], check=True)


def compile_dex():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        compile_java(root)
        classes = sorted((root / PACKAGE).glob('MarbleFace*.class'))
        subprocess.run(['d8', '--release', '--min-api', '28', '--classpath', root, '--output', root, *classes], check=True)
        target = root / 'classes.dex'
        subprocess.run(['dexdump', '-c', target], check=True, capture_output=True)
        return target.read_bytes()


def apply(tree):
    from marble_face_patch import patch
    source = (tree / JAR).read_bytes()
    _check_source(source, SOURCE, JAR)
    if metadata(source) != (tree / TREE).read_bytes():
        raise ValueError('原人脸框架校验树不一致')
    dex = compile_dex()
    _check_source(dex, DEX, 'MarbleFace')
    result = patch(source, dex)
    _check_source(result, TARGET, JAR)
    check = metadata(result)
    _check_source(check, TREE_TARGET, TREE)
    (tree / JAR).write_bytes(result)
    (tree / TREE).write_bytes(check)
