"""仅对 r53 脚本的档位变化加回读，平稳期不增加命令。"""
from marble_idle_sync import PATH, TARGET as SOURCE
from stage_r45_system import _check_source

TARGET = '4a0fc47a51c9e36ccabe2232da7e526bd1544242a257fc0c34643538c0a769be'
VERIFY = r'''# SettingsProvider 可忽略写入失败并返回 0。只在切换档位或重试时核实两项。
verify_refresh() {
    SAVED_MIN=$(settings --user "$FREQ_USER" get system min_refresh_rate 2>/dev/null) || return 1
    SAVED_PEAK=$(settings --user "$FREQ_USER" get system peak_refresh_rate 2>/dev/null) || return 1
    SAVED_MIN=${SAVED_MIN%"$CR"}
    SAVED_PEAK=${SAVED_PEAK%"$CR"}
    [ "$SAVED_MIN" = "$MIN" ] && [ "$SAVED_PEAK" = "$PEAK" ] && return 0

    # 刷新率助手写入实际浮点频率，沿用 RefreshPolicy 的 0.2 Hz 范围。
    case "$SAVED_MIN/$SAVED_PEAK" in *[!0-9./]*) return 1 ;; esac
    LC_ALL=C awk -v low="$MIN" -v high="$PEAK" '
        function matches(rate, target) {
            return rate ~ /^[0-9]+([.][0-9]+)?$/ && rate+0 >= target-0.2 && rate+0 <= target+0.2
        }
        NR == 1 { a = $0 }
        NR == 2 { b = $0 }
        END { exit !(NR == 2 && matches(a, low) && matches(b, high) && a+0 <= b+0) }
    ' <<EOF
$SAVED_MIN
$SAVED_PEAK
EOF
}

'''
EDITS = (
    ('sync_refresh() {', VERIFY + 'sync_refresh() {'),
    ('    # 仅显式 null 表示未设置。读取失败或输出无效时保留原档。', '''    # 读取异常和未设置均可返回 null。首次或原来有明确档位时，再确认一次。
    if [ "$CUR_FREQ" = null ] && [ "$DEFAULT_USER" != "$FREQ_USER" ]; then
        CUR_FREQ=$(settings --user "$FREQ_USER" get secure hw_screen_freq 2>/dev/null) || return 1
        CUR_FREQ=${CUR_FREQ%"$CR"}
    fi
    DEFAULT_USER=""'''),
    ('        CUR_FREQ=${CUR_FREQ:-2}', '''        CUR_FREQ=${CUR_FREQ:-2}
        DEFAULT_USER=$FREQ_USER'''),
    ('    LAST_FREQ=""\n    REPLY=', '''    # 物理模式对所有用户生效。读取档位期间发生用户切换时丢弃本轮请求。
    STILL_USER=$(cmd activity get-current-user 2>/dev/null) || return 1
    [ "${STILL_USER%"$CR"}" = "$FREQ_USER" ] || return 1
    LAST_FREQ=""
    REPLY='''),
    ('    LAST_FREQ=$FREQ_USER/$CUR_FREQ', '''    verify_refresh || return 1
    LAST_FREQ=$FREQ_USER/$CUR_FREQ'''),
    ('LAST_FREQ=""\nLAST_CHARGE=', 'LAST_FREQ=""\nDEFAULT_USER=""\nLAST_CHARGE='),
)


def transform(data):
    _check_source(data, SOURCE, PATH)
    for old, new in EDITS:
        if data.count(old.encode()) != 1:
            raise ValueError('刷新率脚本位置不唯一')
        data = data.replace(old.encode(), new.encode())
    return data


def patch(data):
    result = transform(data)
    _check_source(result, TARGET, PATH)
    return result
