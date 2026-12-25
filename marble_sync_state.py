"""r52 后续合并候选。按用户同步刷新率，拔线清零不被充电重试延迟。"""
import marble_refresh_reply as reply
from marble_refresh_reply import PATH, SOURCE
from stage_r45_system import _check_source

TARGET = '660cfd2cf820e99a9530deb7522314959a096bab034078ac4d7658ffff6182e5'
EDITS = (
    ('LAST_CHARGE="0"', 'LAST_CHARGE="0"\nCHARGE_ATTEMPT=0'),
    ('    CUR_FREQ=$(settings get secure hw_screen_freq', '''    # 同一次轮询中的读取和两次写入必须属于同一用户。
    FREQ_USER=$(cmd activity get-current-user 2>/dev/null) || return 1
    FREQ_USER=${FREQ_USER%"$CR"}
    case "$FREQ_USER" in ''|*[!0-9]*) return 1 ;; esac
    CUR_FREQ=$(settings --user "$FREQ_USER" get secure hw_screen_freq'''),
    ('[ "$CUR_FREQ" = "$LAST_FREQ" ]', '[ "$FREQ_USER/$CUR_FREQ" = "$LAST_FREQ" ]'),
    ('settings put system min_refresh_rate', 'settings --user "$FREQ_USER" put system min_refresh_rate'),
    ('settings put system peak_refresh_rate', 'settings --user "$FREQ_USER" put system peak_refresh_rate'),
    ('LAST_FREQ=$CUR_FREQ', 'LAST_FREQ=$FREQ_USER/$CUR_FREQ'),
    ('        LAST_CHARGE=""', '''        # 广播失败时缓存未知，但仍须记住是否刚尝试清零，避免打破失败退避。
        CHARGE_ATTEMPT=$CUR_CHARGE
        LAST_CHARGE=""'''),
    ('[ -n "$LAST_CHARGE" ] && [ "$LAST_CHARGE" != 0 ]', '[ "$CHARGE_ATTEMPT" != 0 ]'),
)


def patch(data):
    result = reply.patch(data)
    for before, after in EDITS:
        if result.count(before.encode()) != 1:
            raise ValueError(f'同步脚本替换位置不唯一 {before}')
        result = result.replace(before.encode(), after.encode())
    _check_source(result, TARGET, PATH)
    return result
