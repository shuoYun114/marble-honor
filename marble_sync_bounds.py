"""r55 保留物理模式和双服务，修正刷新率写入顺序和插拔线重试。"""
from marble_refresh_policy import STEP, VOTE
from marble_refresh_verify import VERIFY
from marble_sync_workers import PATH, TARGET as SOURCE
from stage_r45_system import _check_source, _replace_once

TARGET = '3756e9849b769fdeacdd7ade532df480323ce0a560c8772b5a90297018904ab4'

# 旧版强制高刷可能留下 Infinity。仅在判断顺序时视为超过目标的值，
# 不能将它当成校准结果，也不能把它写回去。两端均为 Infinity 时先降下限。
READ_BOUNDS = _replace_once(STEP.encode(), b'        END {\n', b'''        END {
            if (a == "Infinity") a = high + 1
            if (b == "Infinity") b = high + 1
''', PATH)

# 单项未知时沿用另一端确定顺序。两端都没有可靠数值时，先解除下限，
# 回读确认后才能写上限。0 表示不限制，不能把读取故障本身当作 0。
READ_BOUNDS = _replace_once(READ_BOUNDS, b'''            min_ok = matches(a, low)
            peak_ok = matches(b, high)
''', b'''            has_peak = b != "null" && b+0 > 0
            if (a == "null" && !has_peak) {
                print "min_refresh_rate", "0.0"
                exit
            }
            min_ok = a != "null" && matches(a, low)
            peak_ok = has_peak && matches(b, high)
''', PATH)
READ_BOUNDS = _replace_once(READ_BOUNDS, b'b+0 > 0 ?', b'has_peak ?', PATH)

OLD_WRITES = b'''    settings --user "$FREQ_USER" put system min_refresh_rate "$MIN" >/dev/null 2>&1 || return 1
    settings --user "$FREQ_USER" put system peak_refresh_rate "$PEAK" >/dev/null 2>&1 || return 1
    verify_refresh || return 1
'''
# 只复用逐项写入与回读。r55 自行选档、失效缓存并确认 1035 回执。
_, WRITE_BOUNDS = VOTE.encode().split(b'    LAST_FREQ=""\n')
# 未初始化时最多需要解除下限、设置上限、收紧下限三次。刚写的项仍为 null 时
# 无法确认是否静默失败，即使重新计算的下一项不同也先退避。
WRITE_BOUNDS = _replace_once(WRITE_BOUNDS, b'for BOUND in 1 2;', b'for BOUND in 1 2 3;', PATH)
CHECK_NEXT = b'        [ "${STEP%% *}" != "$KEY" ] || return 1\n'
WRITE_BOUNDS = _replace_once(WRITE_BOUNDS, CHECK_NEXT, b'''        case "$KEY" in
            min_refresh_rate) [ "$SAVED_MIN" != null ] || return 1 ;;
            peak_refresh_rate) [ "$SAVED_PEAK" != null ] || return 1 ;;
        esac
''' + CHECK_NEXT, PATH)

# 只记明确的插拔状态。重接只提前本次检查，失败延时仍在成功后才复位。
REPLUG = b'''    PLUG=${PLUG%"$CR"}
    case "$LAST_PLUG/$PLUG" in 0/1|0/2) CHARGE_NEXT=0 ;; esac
    case "$PLUG" in 0|1|2) LAST_PLUG=$PLUG ;; esac
'''


def patch(data):
    _check_source(data, SOURCE, PATH)
    # 尚未广播过与已尝试清零必须分开，后者才需要遵守清零失败退避。
    data = _replace_once(data, b'CHARGE_ATTEMPT=0\n', b'CHARGE_ATTEMPT=""\nLAST_PLUG=""\n', PATH)
    due = b'    if [ "$TICK" -ge "$CHARGE_NEXT" ] ||\n'
    data = _replace_once(data, due, REPLUG + due, PATH)
    data = _replace_once(data, VERIFY.encode(), READ_BOUNDS, PATH)
    data = _replace_once(data, OLD_WRITES, WRITE_BOUNDS, PATH)
    _check_source(data, TARGET, PATH)
    return data
