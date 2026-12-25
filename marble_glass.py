"""在首次加载 AbsLayoutParams 前提供与原厂 AGP 一致的窗口模糊默认值。"""

from prepare_dsu_r18 import AGP_PATH
from stage_r45_system import _check_source, _replace_once
from stage_r48_system import AGP_SHA256, PROP, TARGET as SOURCE

WINDOW = 'magic_agp_window_blur_effect_enable'
VIEW = 'sf.hwui.viewBlurBackground'
TARGET = '73661637ed5b5cedd2a56f62ff275ab4a8fca5d87a1dfac2f3d4bf1a7f4a0769'


def patch(content):
    _check_source(content, SOURCE, PROP)
    # 不能等 class main 的 AGPService 写入。AbsLayoutParams 只在 <clinit> 读取一次。
    end = f'{VIEW}=1\n# end of file\n'.encode()
    result = _replace_once(content, end, f'{VIEW}=1\n{WINDOW}=1\n# end of file\n'.encode(), PROP)
    _check_source(result, TARGET, PROP)
    return result


def apply(tree):
    """供其他系统构建阶段调用。先核对 AGP 配置，再改解包树中的一个文件。"""
    _check_source((tree / AGP_PATH).read_bytes(), AGP_SHA256, AGP_PATH)
    prop = tree / PROP
    prop.write_bytes(patch(prop.read_bytes()))
