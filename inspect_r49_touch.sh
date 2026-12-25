#!/usr/bin/env bash
# 设备端只读快照，不读取原始触摸事件。节点不可读时保留未知状态。
set -eu
adb shell -T <<'DEVICE'
set -o pipefail
show_switch() {
    case "$2" in
        0|1) printf '%s=%s\n' "$1" "$2" ;;
        *) printf '%s=unknown\n' "$1" ;;
    esac
}
value=$(settings --user current get secure wakeup_double_switch_state 2>/dev/null) || value=
show_switch switch "$value"
for node in gesture_double_tap_enabled gesture_double_tap_state; do
    value=$(cat "/sys/class/touch/touch_dev/$node" 2>/dev/null) || value=
    show_switch "$node" "$value"
done
logcat -b main -b system -d -v brief -s EasyWakeUpManager PowerGroup PowerManagerService </dev/null | awk '
/^I\/EasyWakeUpManager *\( *[0-9]+\): keycode: (131|224) minKeyCode: 131 maxKeyCode: 142 displayId: (-1|0)$/ {
    print "policy", (/keycode: 224 / ? "WAKE_KEY_224" : "DOUBLE_TOUCH_131")
    next
}
/^W\/EasyWakeUpManager *\( *[0-9]+\): TouchFeature / {
    if (/^W\/EasyWakeUpManager *\( *[0-9]+\): TouchFeature user unavailable$/) print "touch USER_UNAVAILABLE"
    if (/^W\/EasyWakeUpManager *\( *[0-9]+\): TouchFeature scheduling failed$/) print "touch SCHEDULING_FAILED"
    if (/TouchFeature unavailable for double tap$/) print "touch UNAVAILABLE"
    if (/TouchFeature rejected double tap$/) print "touch REJECTED"
    if (/TouchFeature double tap failed$/) print "touch FAILED"
    if (/^W\/EasyWakeUpManager *\( *[0-9]+\): TouchFeature retry settings unavailable$/) print "touch SETTINGS_UNAVAILABLE"
    next
}
/^I\/PowerGroup *\( *[0-9]+\): Waking up power group from (Asleep|Dozing|Dreaming) \(groupId=0, uid=[0-9]+, reason=/ ||
/^I\/PowerManagerService *\( *[0-9]+\): Waking up from (Asleep|Dozing|Dreaming) \(uid=[0-9]+, reason=/ {
    match($0, / (Asleep|Dozing|Dreaming) /)
    state = substr($0,RSTART+1,RLENGTH-2)
    mainGroup = /^I\/PowerGroup/
    sub(/^[^,]*\(groupId=0, /, "")
    sub(/^I\/PowerManagerService[^,]*\(uid=/, "uid=")
    if (!sub(/^uid=[0-9]+, reason=/, "")) next
    if (!match($0, /^WAKE_REASON_(WAKE_KEY|POWER_BUTTON|TAP|DOUBLE_TAP|GESTURE|PICKUP|LIFT|WAKE_MOTION),/)) next
    reason = substr($0,1,RLENGTH-1)
    source = ""
    if (/^WAKE_REASON_TAP, details=EasyWakeUpManager\)\.\.\.$/) source = " EASY_WAKE"
    if (/^WAKE_REASON_WAKE_KEY, details=android\.policy:KEY\)\.\.\.$/) source = " POLICY_KEY"
    print (mainGroup ? "group0 " : "") state,reason source
}'
DEVICE
