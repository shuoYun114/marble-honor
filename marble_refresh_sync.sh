#!/system/bin/sh
# Marble MagicOS 11 物理刷新率与快充显示同步服务
LAST_FREQ=""
LAST_CHARGE="0"
TICK=0

CR=$(printf '\r')
while true; do
    if READY=$(service check SurfaceFlinger 2>/dev/null); then
        case "${READY%"$CR"}" in
            'Service SurfaceFlinger: found'|found) break ;;
        esac
    fi
    sleep 1
done

while [ "$(getprop sys.boot_completed)" != "1" ]; do
    sleep 1
done

sleep 2

# r45 首次启动默认放行仅充电模式下 USB 调试与 YOYO 语音主开关（仅初始化一次，不覆盖用户手动设置）
if [ "$(getprop persist.sys.marble.r45_defaults_seeded 2>/dev/null)" != "1" ]; then
    settings put global allow_charging_adb 1 >/dev/null 2>&1
    setprop persist.sys.magicvoice.ai_voice_control_feature_main_switch 1 >/dev/null 2>&1
    setprop persist.sys.marble.r45_defaults_seeded 1 >/dev/null 2>&1
fi

detect_quick_charge() {
    DUMP=$(dumpsys battery 2>/dev/null) || return 1
    AC=""
    USB=""
    STATUS=""
    MAX_CUR=""
    MAX_VOL=""
    while IFS= read -r LINE; do
        LINE="${LINE%"$CR"}"
        case "$LINE" in
            *"AC powered: "*) AC="${LINE#*AC powered: }" ;;
            *"USB powered: "*) USB="${LINE#*USB powered: }" ;;
            *"status: "*) [ -z "$STATUS" ] && STATUS="${LINE#*status: }" ;;
            *"Max charging current: "*) MAX_CUR="${LINE#*Max charging current: }" ;;
            *"Max charging voltage: "*) MAX_VOL="${LINE#*Max charging voltage: }" ;;
        esac
    done <<EOF
$DUMP
EOF

    # 不完整或异常的快照不代表已拔线或普通充电。
    if [ "$AC" != true ] && [ "$USB" != true ]; then
        [ "$AC" = false ] && [ "$USB" = false ] || return 1
        echo 0
        return
    fi
    case "$STATUS" in
        2|5) ;;
        1|3|4) echo 0; return ;;
        *) return 1 ;;
    esac
    case "$MAX_CUR" in ''|*[!0-9]*) return 1 ;; esac
    case "$MAX_VOL" in ''|*[!0-9]*) return 1 ;; esac

    # 换算为毫瓦（mW）：避免 32 位整数溢出
    CUR_MA=$((MAX_CUR / 1000))
    VOL_MV=$((MAX_VOL / 1000))
    POWER_MW=$((CUR_MA * VOL_MV / 1000))

    if [ "$POWER_MW" -ge 27000 ]; then
        # >= 27W（如小米 33W/55W/67W 原装快充或大功率 PPS/PD）-> 荣耀超级快充
        echo "3"
    elif [ "$POWER_MW" -ge 15000 ]; then
        # 15W ~ 26.9W（如 18W/20W QC/PD 快充）-> 荣耀快充
        echo "2"
    else
        echo "0"
    fi
}

sync_refresh() {
    CUR_FREQ=$(settings get secure hw_screen_freq 2>/dev/null) || return 1
    CUR_FREQ=${CUR_FREQ%"$CR"}
    # 仅显式 null 表示未设置。读取失败或输出无效时保留原档。
    if [ "$CUR_FREQ" = null ]; then
        CUR_FREQ=$(getprop msc.agp.screen_default_freq 2>/dev/null) || return 1
        CUR_FREQ=${CUR_FREQ%"$CR"}
        CUR_FREQ=${CUR_FREQ:-2}
    fi
    case "$CUR_FREQ" in
        0) MODE=0; MIN=60.0;  PEAK=60.0 ;;
        3) MODE=2; MIN=90.0;  PEAK=90.0 ;;
        1) MODE=1; MIN=120.0; PEAK=120.0 ;;
        2) MODE=1; MIN=60.0;  PEAK=120.0 ;; # 智能档保持物理 120Hz
        *) return 1 ;;
    esac
    [ "$CUR_FREQ" = "$LAST_FREQ" ] && return 0

    # 部分成功后原档也可能失效，下一次按最新用户设置完整重试。
    LAST_FREQ=""
    service call SurfaceFlinger 1035 i32 "$MODE" >/dev/null 2>&1 || return 1
    settings put system min_refresh_rate "$MIN" >/dev/null 2>&1 || return 1
    settings put system peak_refresh_rate "$PEAK" >/dev/null 2>&1 || return 1
    LAST_FREQ=$CUR_FREQ
}

sync_charge() {
    if [ "$PLUG" = 0 ]; then
        CUR_CHARGE=0
    else
        CUR_CHARGE=$(detect_quick_charge) || return 1
    fi
    if [ "$CUR_CHARGE" != "$LAST_CHARGE" ] ||
       { [ "$CUR_CHARGE" != 0 ] && [ $((TICK % 6)) -eq 0 ]; }; then
        LAST_CHARGE=""
        am broadcast --user all -a hihonor.intent.action.BATTERY_QUICK_CHARGE -f 0x60000000 --es quick_charge_status "$CUR_CHARGE" >/dev/null 2>&1 || return 1
        LAST_CHARGE=$CUR_CHARGE
    fi
}

# 两路独立退避 2、4、8 秒，不阻塞主循环或反复调用失败的系统服务。
FREQ_NEXT=0
FREQ_DELAY=2
CHARGE_NEXT=0
CHARGE_DELAY=2
while true; do
    if [ "$TICK" -ge "$FREQ_NEXT" ] &&
       { [ $((TICK % 30)) -eq 0 ] || [ "$(getprop debug.tracing.screen_state 2>/dev/null)" != 1 ]; }; then
        if sync_refresh; then
            FREQ_DELAY=2
        else
            FREQ_NEXT=$((TICK + FREQ_DELAY))
            [ "$FREQ_DELAY" -ge 8 ] || FREQ_DELAY=$((FREQ_DELAY * 2))
        fi
    fi

    # 保留 2 秒轮询、6 秒快充保活。明确拔线时无需等待 battery 查询恢复。
    if [ $((TICK % 2)) -eq 0 ]; then
        PLUG=$(getprop debug.tracing.plug_type 2>/dev/null) || PLUG=""
        if [ "$TICK" -ge "$CHARGE_NEXT" ] ||
           { [ "$PLUG" = 0 ] && [ -n "$LAST_CHARGE" ] && [ "$LAST_CHARGE" != 0 ]; }; then
            if sync_charge; then
                CHARGE_NEXT=0
                CHARGE_DELAY=2
            else
                CHARGE_NEXT=$((TICK + CHARGE_DELAY))
                [ "$CHARGE_DELAY" -ge 8 ] || CHARGE_DELAY=$((CHARGE_DELAY * 2))
            fi
        fi
    fi
    TICK=$((TICK + 1))
    sleep 1
done
