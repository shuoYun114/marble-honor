"""r54 同步服务仅提交 DisplayModeDirector 的设置投票，保留助手的面板频率。"""
from marble_charge_reply import PATH, TARGET as SOURCE
from marble_refresh_verify import VERIFY
from stage_r45_system import _check_source, _replace_once

TARGET = '9083a0e6086ad7d67fe4f9d8c50ff97ac754be24d18295ae1767dd2f8b69d415'

STEP = r'''# 仅在换用户、切档和重试时读取。每次最多决定一项写入，写后重新判断两端。
refresh_step() {
    # 未设置和短暂读取故障都可能返回 null。再次确认，避免抹掉助手刚写的值。
    for READ in 1 2; do
        SAVED_MIN=$(settings --user "$FREQ_USER" get system min_refresh_rate 2>/dev/null) || return 1
        SAVED_PEAK=$(settings --user "$FREQ_USER" get system peak_refresh_rate 2>/dev/null) || return 1
        SAVED_MIN=${SAVED_MIN%"$CR"}
        SAVED_PEAK=${SAVED_PEAK%"$CR"}
        [ "$SAVED_MIN" != null ] && [ "$SAVED_PEAK" != null ] && break
    done
    if [ "$SAVED_MIN" = "$MIN" ] && [ "$SAVED_PEAK" = "$PEAK" ]; then
        STEP=ready
        return 0
    fi

    # 与 RefreshPolicy 一致，菜单整数和面板频率允许相差 0.2 Hz。
    STEP=$(LC_ALL=C awk -v low="$MIN" -v high="$PEAK" '
        function valid(rate) { return rate == "null" || rate ~ /^[0-9]+([.][0-9]+)?$/ }
        function matches(rate, target) { return rate+0 >= target-0.2 && rate+0 <= target+0.2 }
        NR == 1 { a = $0 }
        NR == 2 { b = $0 }
        END {
            if (NR != 2 || !valid(a) || !valid(b)) exit 1
            min_ok = matches(a, low)
            peak_ok = matches(b, high)
            if (min_ok && peak_ok && a+0 <= b+0) {
                print "ready"
            } else if (min_ok) {
                # 固定档已有一端校准时，另一端沿用同一面板值。
                print "peak_refresh_rate", (low == high ? a : high)
            } else if (peak_ok) {
                print "min_refresh_rate", (low == high ? b : low)
            } else if (b+0 > 0 ? low+0 > b+0 : a+0 <= high+0) {
                # 新下限超过旧上限时先升上限。上限缺失时参考旧下限。
                print "peak_refresh_rate", high
            } else {
                print "min_refresh_rate", low
            }
        }
    ' <<EOF
$SAVED_MIN
$SAVED_PEAK
EOF
    ) || return 1
}

'''

VOTE = r'''    # 固定档收窄上下限，智能档交给 DisplayModeDirector 在面板范围内调度。
    case "$CUR_FREQ" in
        0) MIN=60.0;  PEAK=60.0 ;;
        3) MIN=90.0;  PEAK=90.0 ;;
        1) MIN=120.0; PEAK=120.0 ;;
        2) MIN=60.0;  PEAK=120.0 ;;
        *) return 1 ;;
    esac
    [ "$FREQ_USER/$CUR_FREQ" = "$LAST_FREQ" ] && return 0

    # 部分成功后，即便用户切回原档也要重新核实。每次写入前复核前台用户。
    LAST_FREQ=""
    refresh_step || return 1
    for BOUND in 1 2; do
        STILL_USER=$(cmd activity get-current-user 2>/dev/null) || return 1
        [ "${STILL_USER%"$CR"}" = "$FREQ_USER" ] || return 1
        [ "$STEP" = ready ] && break
        KEY=${STEP%% *}
        settings --user "$FREQ_USER" put system "$KEY" "${STEP#* }" >/dev/null 2>&1 || return 1
        # SettingsProvider 可能静默拒绝第一项。确认后再写第二项，避免瞬时倒置。
        refresh_step || return 1
        [ "${STEP%% *}" != "$KEY" ] || return 1
    done
    [ "$STEP" = ready ] || return 1
'''


def transform(data):
    _check_source(data, SOURCE, PATH)
    data = _replace_once(data, VERIFY.encode(), STEP.encode(), PATH)
    start = data.index(b'    case "$CUR_FREQ" in')
    end = data.index(b'    LAST_FREQ=$FREQ_USER/$CUR_FREQ', start)
    return data[:start] + VOTE.encode() + data[end:]


def patch(data):
    result = transform(data)
    _check_source(result, TARGET, PATH)
    return result
