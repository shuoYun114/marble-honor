"""基于 r52 用户同步补丁，降低息屏和息屏显示期间的刷新率查询频率。"""
import marble_sync_state as state
from marble_sync_state import PATH, SOURCE
from stage_r45_system import _check_source

TARGET = '54bc53c71d72219b59fe9b1dc76cba6f5c53ecaac79e10c3cf2024dd45bd0f57'
OLD = b'''while true; do
    if [ "$TICK" -ge "$FREQ_NEXT" ] &&
       { [ $((TICK % 30)) -eq 0 ] || [ "$(getprop debug.tracing.screen_state 2>/dev/null)" != 1 ]; }; then
'''
NEW = b'''refresh_due() {
    [ $((TICK % 30)) -eq 0 ] && return 0
    SCREEN_STATE=$(getprop debug.tracing.screen_state 2>/dev/null) || return 0
    case "${SCREEN_STATE%"$CR"}" in
        1|3|4) return 1 ;;  # OFF, DOZE, DOZE_SUSPEND
        *) return 0 ;;
    esac
}

while true; do
    if [ "$TICK" -ge "$FREQ_NEXT" ] && refresh_due; then
'''


def patch(data):
    result = state.patch(data)
    if result.count(OLD) != 1:
        raise ValueError('刷新率轮询条件位置不唯一')
    result = result.replace(OLD, NEW)
    _check_source(result, TARGET, PATH)
    return result
