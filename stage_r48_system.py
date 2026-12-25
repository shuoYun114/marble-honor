"""r48 独立候选，恢复荣耀视图模糊的启动默认值。"""

from prepare_dsu_r18 import replace_tar_entry
from stage_r45_system import _check_source, _replace_once

RELEASE = 'r48-blur'
PROP = 'system/build.prop'
SOURCE = '82ab2b82334a239c09da00636f4e809b4f393e8c9d557c3b30416044e47299fa'
TARGET = '5c3c16173af3272bcf9821793ad7eb9329c7c54157816fc87f12871df50e4376'
AGP_SHA256 = 'efe99bf5992c1fc00020ec6ffae3af39f95e1362f4c7ab0687fdbe09df4e9f54'


def patch_blur(content):
    _check_source(content, SOURCE, PROP)
    # HnViewBlurController 静态初始化只读一次。沿用 AGP 配置，仍允许 AGP 后续写入。
    end = b'# end of file\n'
    result = _replace_once(content, end, b'sf.hwui.viewBlurBackground=1\n' + end, PROP)
    _check_source(result, TARGET, PROP)
    return result


def system_plan(release=RELEASE):
    if release != RELEASE:
        raise ValueError(f'未知 r48 候选 {release}')
    return {PROP: patch_blur}, {PROP: TARGET}


def stage_system(source, destination):
    if source.resolve() == destination.resolve():
        raise ValueError('不得覆写 r47-window 基线')
    replace_tar_entry(source, destination, PROP, patch_blur)
