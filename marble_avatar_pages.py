"""从 r58 原厂 MagicVoice 只读生成头像分页 DEX 候选，不写入 APK 或系统镜像。"""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import marble_radio_binding as tools
from preflight_r58 import RELEASE, WORK
from stage_r45_system import _check_source
from stage_r50_system import read

IMAGE = WORK / (RELEASE + '-trial/system.img')
APK = 'system/priv-app/MagicVoice/MagicVoice.apk'
APK_SHA = 'db913d8ffc5c4ed293426d96a3a531c188399d227dad1a0c85d99ed0f3d44101'
DEX_SOURCE = 'de2657dde8320503df431e3e6ba1d80a7f5674b8e2d267dde346de42b1256d51'
DEX_TARGET = '62a20e7cdd482bd552d17eb9bc2cad7a3c8af699de6a5159d3735b0264d548c1'
EXTRA = 'c4bbeb48801b1a6d578f5664413d2b800df841bdb0cd32da3a4f1ccf1367c7dd'
HERE = Path(__file__).resolve().parent / 'avatar-pages'
COMMON = (tools.OUTGOING, tools.PATCHER, tools.TOOLS / 'CheckTouch.java')
PINS = {
    **{p: tools.PINS[p] for p in (tools.JADX, *COMMON)},
    HERE / 'PagePatch.java': '7e43bb94b738444a10824fa0635ebd8de3cdfea755220f1cf75f3b57ad529cba',
    HERE / 'Repository.smali': '4ec9cd0d8dd8931584a713833c72ee5c50988c71a10b8989fc8c0b0de47f0ca8',
    HERE / 'Callback.smali': '383081f4cb1284a6ad0f4971d856567595d8143d79382d8b9d8cc45904add85b',
}


def original(image=IMAGE):
    data = read(image, APK)
    _check_source(data, APK_SHA, APK)
    with ZipFile(BytesIO(data)) as archive:
        dex = archive.read('classes2.dex')
    _check_source(dex, DEX_SOURCE, '原厂头像分页 DEX')
    return dex


def candidate(dex):
    _check_source(dex, DEX_SOURCE, '原厂头像分页 DEX')
    for path, digest in PINS.items():
        _check_source(path.read_bytes(), digest, str(path))
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, after, extra = [root / name for name in ('before.dex', 'after.dex', 'extra.dex')]
        before.write_bytes(dex)
        subprocess.run(['javac', '-cp', tools.JADX, '-d', root, *COMMON, HERE / 'PagePatch.java'], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{tools.JADX}:{root}', 'PagePatch', before, after, extra,
                        HERE / 'Repository.smali', HERE / 'Callback.smali'], check=True)
        _check_source(extra.read_bytes(), EXTRA, '头像分页辅助 DEX')
        subprocess.run(['dexdump', '-c', after], capture_output=True, check=True)
        result = after.read_bytes()
    _check_source(result, DEX_TARGET, '头像分页候选 DEX')
    return result


if __name__ == '__main__':
    print('独立头像分页候选 SHA-256', sha256(candidate(original())).hexdigest())
