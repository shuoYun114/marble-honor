"""Restore a missing primary data subscription on the pinned honor276 build."""
from hashlib import sha256
from marble_idle276 import SCRIPT
from marble_repair276 import PINS as REPAIR
from marble_sync_workers import RC, RC_TARGET

SOURCE = {SCRIPT: REPAIR[SCRIPT], RC: RC_TARGET}
INIT = b'''
service marble_data_restore /system/bin/sh /system/bin/marble_refresh_sync.sh data
    class late_start
    user shell
    group shell log
    disabled
    oneshot
    seclabel u:r:shell:s0

on property:sys.boot_completed=1
    start marble_data_restore

on property:gsm.sim.state=* && property:sys.boot_completed=1
    start marble_data_restore
'''

DATA = b'''# honor276 ISub.Stub 31 takes one subscription ID. Only recover an unset default.
if [ "${1-}" = data ]; then
    requested=
    for delay in 0 2 5 10 20 30 60 120 120; do
        sleep "$delay"
        stored=$(settings get global multi_sim_data_call) || continue
        case "$stored" in
            null) ;;
            '') continue ;;
            *) [ "$stored" = "$requested" ] || exit 0 ;;
        esac
        slot=$(settings get system switch_dual_card_slots) || continue
        case "$slot" in 0|1) ;; *) continue ;; esac
        case "$(settings get global user_datacall_sub)" in null|"$slot") ;; *) continue ;; esac
        sub= ready= loaded= current=
        while IFS= read -r line; do
            case "$line" in
                "  Logical SIM slot $slot: subId="*) sub=${line##*=} ;;
                "mSimState[$slot]=LOADED") ready=1 ;;
                areAllSubscriptionsLoaded=true) loaded=1 ;;
                defaultDataSubId=*) current=${line#*=} ;;
            esac
        done <<EOF_SUB
$(dumpsys isub)
EOF_SUB
        case "$sub" in ''|0|*[!0-9]*) continue ;; esac
        [ "$ready:$loaded" = 1:1 ] || continue
        if [ "$stored" = "$sub" ] && [ "$current" = "$sub" ]; then
            log -t MarbleData "confirmed slot $slot in settings and isub"
            exit 0
        fi
        [ "$stored:$current" = null:-1 ] || continue
        [ "$(settings get system switch_dual_card_slots)" = "$slot" ] || continue
        case "$(settings get global user_datacall_sub)" in null|"$slot") ;; *) continue ;; esac
        [ "$(settings get global multi_sim_data_call)" = null ] || continue
        requested=$sub
        log -t MarbleData "missing default, requesting slot $slot"
        service call isub 31 i32 "$sub" >/dev/null
        sleep 1
        if [ "$(settings get global multi_sim_data_call)" = "$sub" ] &&
           dumpsys isub | grep -Fx "defaultDataSubId=$sub" >/dev/null; then
            log -t MarbleData "confirmed slot $slot in settings and isub"
            exit 0
        fi
        log -t MarbleData 'selection unconfirmed, retry pending'
    done
    log -t MarbleData 'no confirmed selection before timeout'
    exit 1
fi

'''


def patch(path, data):
    if sha256(data).hexdigest() != SOURCE[path]:
        raise ValueError(path)
    if path == RC:
        return data + INIT
    start = data.index(b'# r63 ISub.Stub')
    end = data.index(b'while true; do', start)
    header, rest = (data[:start] + data[end:]).split(b'\n', 1)
    return header + b'\n' + DATA + rest


PINS = {'system/bin/marble_refresh_sync.sh': '7d3a0f6aaff6a6d0497eda9a3bbd79056c0c9acd89df9a22fb1a94e01cdcbdb3', 'system/etc/init/marble_refresh_sync.rc': '946a5895640cc294f31bf703553b76c56dca0449badc9be0730633f5c32fffa3'}
