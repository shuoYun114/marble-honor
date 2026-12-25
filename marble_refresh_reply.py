"""识别 r52 的 SurfaceFlinger 物理模式切换回执。仅用于后续合并，不覆盖已发布脚本。"""
from marble_sync import PATH, TARGET as SOURCE
from stage_r45_system import _check_source

TARGET = 'fe6a27b1a22d60197f15d0de36c2cdf64d7b330e90c07cd865109a934c4156aa'
OLD = b'    service call SurfaceFlinger 1035 i32 "$MODE" >/dev/null 2>&1 || return 1\n'
NEW = b'''    REPLY=$(service call SurfaceFlinger 1035 i32 "$MODE" 2>/dev/null) || return 1
    [ "${REPLY%"$CR"}" = 'Result: Parcel(NULL)' ] || return 1
'''


def patch(data):
    _check_source(data, SOURCE, PATH)
    if data.count(OLD) != 1:
        raise ValueError('物理模式调用位置变化')
    result = data.replace(OLD, NEW)
    _check_source(result, TARGET, PATH)
    return result
