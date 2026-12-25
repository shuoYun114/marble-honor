"""从已发布的 r58 整包只读提取启动逻辑。仅生成内存中的独立 DEX 候选。"""
from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from marble_telephony_recovery import COMMON, JADX, PINS as TOOL_PINS
from preflight_r58 import WORK
from stage_r45_system import _check_source
from stage_r50_system import read

ARCHIVE = WORK / 'DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r58-background-freezer-metadata-trial.zip'
PART = 'system_ext.img'
PART_SHA = '9f4aa3979315048c4e2099c195ee4b9286454da8d5877b707ea3771400d26880'
APK = 'app/HnSecurityServer/HnUniKeystoreService.apk'
APK_SHA = 'd9e4ac0cab338de00a2efc645458b5b4b455c63e61808505af9e1e859cfc450d'
DEX_SHA = 'f3cb0686bb07c61d9b3874572f9786d7a551140fbe2cc1d5a29a3214b2d1dca6'


HERE = Path(__file__).resolve().parent / 'service-start'
PATCH = HERE / 'StartPatch.java'
TASK = HERE / 'MarbleServiceStart.smali'
PINS = {
    **{p: TOOL_PINS[p] for p in (JADX, *COMMON)},
    PATCH: '25490a8411a9de526c125a7cbe881fe5d55994d588f54ece49e19e824bd41f95',
    TASK: '2064cab9463900dbb720c9e638eeeee02fee0ea07f28b54f6115ee575f191902',
}
HELPER = '025d5b5375f2998a35786194d4bc128264e656f283c871b1987f55b4cfc0fe2f'
DEX_TARGET = '28894df59f305520308a363571571d46a7d67eda3dd9e562d0c30dcd776c0484'


def original():
    with ZipFile(ARCHIVE) as archive:
        if archive.getinfo(PART).file_size != 128045056:
            raise ValueError('r58 system_ext 长度不符')
        image = archive.read(PART)
    _check_source(image, PART_SHA, PART)
    with TemporaryDirectory() as tmp:
        source = Path(tmp) / PART
        source.write_bytes(image)
        apk = read(source, APK)
    _check_source(apk, APK_SHA, APK)
    with ZipFile(BytesIO(apk)) as archive:
        dex = archive.read('classes.dex')
    _check_source(dex, DEX_SHA, 'r58 huksplugin DEX')
    return dex


def candidate(dex):
    _check_source(dex, DEX_SHA, 'r58 huksplugin DEX')
    for path, pin in PINS.items():
        _check_source(path.read_bytes(), pin, str(path))
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, after, helper = [root / p for p in ('before.dex', 'after.dex', 'helper.dex')]
        before.write_bytes(dex)
        subprocess.run(['javac', '-cp', JADX, '-d', root, *COMMON, PATCH], check=True)
        subprocess.run(['java', '-cp', f'{JADX}:{root}', 'StartPatch', before, after, TASK, helper], check=True)
        _check_source(helper.read_bytes(), HELPER, '启动任务 DEX')
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
    _check_source(result, DEX_TARGET, '异步启动候选 DEX')
    return result
