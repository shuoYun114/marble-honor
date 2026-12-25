#!/usr/bin/env bash
# 用 ANDROID_SERIAL 选设备。过滤器作为参数传给手机端 awk，不落盘。
set -eu
cd "$(dirname "$0")"
filter=$(<inspect_r46_sms.awk)
[[ $filter != *"'"* ]] || exit 2
inspect() {
    adb shell -T "set -o pipefail; $1 | awk '$filter'" </dev/null
}
case ${1:-snapshot} in
    snapshot)
        if ! adb shell -T "set -o pipefail; dumpsys hwCarrierConfig 2>/dev/null | awk -v vendor=1 '$filter'" </dev/null; then
            printf 'carrier: VENDOR_QUERY_UNAVAILABLE\n' >&2
        fi
        # 在设备上归纳属性可见性。Shell 看不到时，无法区分空值和读取权限不足。
        adb shell -T 'if command -v getprop >/dev/null; then
            for slot in 0 1; do
                if ! value=$(getprop "persist.sys.opkey$slot" 2>/dev/null); then
                    state=unknown
                else
                    case "$value" in
                        *[![:space:]]*) state=visible ;;
                        *) state=empty_or_hidden ;;
                    esac
                fi
                printf "slot=%s opkey=%s\n" "$slot" "$state"
            done
        fi' </dev/null
        for service in carrier_config phone isms; do
            inspect "dumpsys $service"
        done
        # logcat 在过滤参数内继续拆分空格。先筛事件文本，再由手机端 awk 核对完整标签。
        inspect 'logcat -b radio -b main -d -v threadtime -e "Initializing cache|receive ACTION_CFG_UPDATE|SIM_IO error 66|serviceDied|has died\.|EVENT_RADIO_PROXY_DEAD|EVENT_AIDL_PROXY_DEAD|RadioProxy getService/setResponseFunctions|ServiceProxy getService/setResponseFunctions|getRadioProxy: mRadioProxy == null|getRadioServiceProxy: serviceProxy == null|SMS received pdu size=|SMS handled result:|SMS Received with a PDU|Failed to acknowledgeSms|recordFlag check fail|querySimMatchRule return null|updateIccid iccid=|updateGImsi mccmnc=|updateGMCCMNC mccmnc=|updateCImsi mccmnc=|HW_CARRIER_SERVICE_INITED|HW_CARRIER_FILE_AFTER_LOADED|no need to call updateSimFileInfo|sent request special files|reportSpecialFileComplete|requestSpecialFile return fail|updateSimFileInfo to policy|Broadcast CARRIER_CONFIG_CHANGED for phone|System unlocked|Received CCC for slot|Received Carrier Config Changed for SlotId|subId changed for slot|ImsManager: connection"' ;;
    radio)
        inspect 'logcat -b radio -T 1 -v threadtime' ;;
    weather)
        adb shell -T 'cmd location is-location-enabled --user 0'
        inspect 'dumpsys location'
        inspect 'dumpsys package com.hihonor.android.totemweather'
        for op in COARSE_LOCATION FINE_LOCATION; do
            if ! adb shell -T "set -o pipefail; cmd appops get --user 0 com.hihonor.android.totemweather $op | awk -v op=$op '$filter'" </dev/null; then
                printf 'weather %s query_failed\n' "$op"
            fi
        done
        inspect 'logcat -b main -b system -d -v brief -s HnLBSService HnNLPService ServiceWatcher HwLocationManagerService LocationManagerService TotemWeather_17.1.7.258' ;;
    *) exit 2 ;;
esac
