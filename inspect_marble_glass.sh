#!/usr/bin/env bash
# 设备端只读快照。SystemUI 可能包含整条通知，原文和错误信息都不能回传。
set -eu
adb shell -T <<'DEVICE'
exec 2>/dev/null
set -o pipefail
magic=$(getprop ro.build.version.magic </dev/null) || magic=
case "$magic" in *[[:space:]]*) magic= ;; esac
case "$magic" in
    MagicOS_11*) ;;
    *) echo 'glass=skipped'; exit 0 ;;
esac

# 只统计完整匹配的布尔行。多条通知的字段合并，缺失、矛盾或命令失败均为未知。
show_flags() {
    labels=$1
    shift
    if summary=$("$@" </dev/null | awk -v labels="$labels" '
        BEGIN { n = split(labels, names, /[|]/) }
        {
            sub(/^[ \t]+/, "")
            for (i = 1; i <= n; i++) {
                if ($0 == names[i] ": true") yes[i] = 1
                if ($0 == names[i] ": false") no[i] = 1
            }
        }
        END {
            for (i = 1; i <= n; i++)
                print names[i] ": " (yes[i] == no[i] ? "unknown" : yes[i] ? "true" : "false")
        }'); then
        printf '%s\n' "$summary"
    else
        (IFS='|'; for label in $labels; do printf '%s: unknown\n' "$label"; done)
    fi
}

show_value() {
    filtered=unknown
    case "$1" in
        init.svc.AGPService)
            case "$2" in running|stopped|stopping|restarting) filtered=$2 ;; esac ;;
        transparency_material)
            case "$2" in [0-9]|[0-9][0-9]) filtered=$2 ;; esac ;;
        transparency_value)
            case "$2" in [0-9]|[0-9][0-9]|100) filtered=$2 ;; esac ;;
        *)
            case "$2" in 0|1|true|false) filtered=$2 ;; esac ;;
    esac
    printf '%s=%s\n' "$1" "$filtered"
}

show_flags 'Blur supported on device|Blur enabled' wm disable-blur
value=$(settings get global systemui_current_transparent_mode </dev/null) || value=
show_value systemui_current_transparent_mode "$value"
# HnUiModeManagerServiceEx 读取 system_current_transparent_mode，单独保留兼容键的查询。
for key in system_current_transparent_mode TRANSPARENCY_MAIN_SWITCH transparency_material transparency_value blur_force_close; do
    value=$(settings --user current get system "$key" </dev/null) || value=
    show_value "$key" "$value"
done
for key in sf.hwui.viewBlurBackground magic_agp_window_blur_effect_enable init.svc.AGPService; do
    value=$(getprop "$key" </dev/null) || value=
    show_value "$key" "$value"
done
show_flags 'mWindowHasBlurs|mIsWindowBlur|mIsUseTwiceBlur|isSupportRealTimeBlurOnKeyguard' \
    dumpsys activity service com.android.systemui/.SystemUIService
DEVICE
