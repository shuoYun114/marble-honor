"""单独生成 YOYO 头像下载任务无流量时的回收候选，不覆盖已预检镜像。"""

from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from prepare_dsu_r18 import WORK
from r46_doubletap import INPUTS, JADX, TOOLS as DEX_TOOLS
from r46_freezer import TARGET as FREEZER_SHA256, patch_freezer
from r46_jar import replace_stored_dex
from stage_r45_system import _check_source


TOOLS = Path(__file__).resolve().parent / 'avatar-r46'
PATH = 'system/framework/services.jar'
TARGET = '8d45f65df1e61d9d62d8eabecbf666b385659cbda520a34de541f6bf2ff4721c'
DEX_BEFORE = 'd49b18041c01c92ca60d7b5cd82c38b868401302c77828c979de98aa2da086b6'
DEX_AFTER = '10e0a4d685eb4b3ad03fe75a685597195df701060a8adf597f65f2739d593724'
PINS = {
    JADX: INPUTS[JADX],
    DEX_TOOLS / 'CheckTouch.java': INPUTS[DEX_TOOLS / 'CheckTouch.java'],
    TOOLS / 'AvatarPatch.java': '24ac80fc06a68d118ce2fd5e58cbe769e42bb6b52b6813ab491e103d2cd13731',
    TOOLS / 'JobServiceContext.java': 'ce879c51e81492beec72afac451cf1e23e91ab4bc6ada7b91664b0f5abce8dbe',
    TOOLS / 'stubs/ComponentName.java': 'b1eb68c7151d0c983f8d731c2c8ec2887ee833546129dfcb8b5b379ff129912a',
    TOOLS / 'stubs/JobInfo.java': '778690895f03195a9e8e0c27a9346372d4c08c4e6d2eec8c1e60d2c2b85d82fd',
    TOOLS / 'stubs/JobStatus.java': '23e6295efc2f023f40523b9daae885d54cd163d3084995efb9e55d18e2024470',
    TOOLS / 'stubs/TrafficStats.java': 'a4e1b5042cf597757a70e1a8557119a11167c59c22ab00986149abba7d25ffb9',
}


@lru_cache(maxsize=1)
def _rewrite(dex):
    _check_source(dex, DEX_BEFORE, 'classes2.dex')
    for path, pin in PINS.items():
        _check_source(path.read_bytes(), pin, str(path))
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        src, dst, helper = root / 'before.dex', root / 'after.dex', root / 'helper'
        helper.mkdir()
        src.write_bytes(dex)
        stubs = [file for file in PINS if file.parent == TOOLS / 'stubs']
        subprocess.run(['javac', '--release', '11', '-g:none', '-d', root,
                        TOOLS / 'JobServiceContext.java', *stubs], check=True)
        # 不把宿主测试的 Android 桩类传给 D8。
        subprocess.run(['d8', '--min-api', '28', '--release', '--output', helper,
                        root / 'com/android/server/job/JobServiceContext.class'], check=True)
        subprocess.run(['javac', '-cp', JADX, '-d', root, DEX_TOOLS / 'CheckTouch.java',
                        TOOLS / 'AvatarPatch.java'], check=True)
        subprocess.run(['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'AvatarPatch',
                        src, helper / 'classes.dex', dst], check=True)
        subprocess.run(['dexdump', '-c', dst], check=True)
        updated = dst.read_bytes()
        _check_source(updated, DEX_AFTER, '头像任务 classes2.dex')
        return updated


def patch_avatar(content):
    before = patch_freezer(content)
    _check_source(before, FREEZER_SHA256, PATH)
    result = replace_stored_dex(before, 'classes2.dex', _rewrite)
    _check_source(result, TARGET, PATH)
    return result


if __name__ == '__main__':
    directory = WORK / 'r46-avatar'
    if directory.exists() or directory.is_symlink():
        raise FileExistsError(directory)
    data = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + PATH, WORK / 'r45/system.img'])
    with TemporaryDirectory(dir=WORK) as tmp:
        pending = Path(tmp) / 'candidate'
        pending.mkdir()
        output = pending / 'services.jar'
        output.write_bytes(patch_avatar(data))
        _check_source(output.read_bytes(), TARGET, PATH)
        pending.rename(directory)
    print(f'独立候选：{directory}/services.jar，SHA-256 {TARGET}')
