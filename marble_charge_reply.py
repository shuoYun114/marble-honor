"""r53 同步服务的快充显示回执与重启恢复，包含刷新率写后校验。"""
import marble_refresh_verify as refresh
from marble_refresh_verify import PATH, SOURCE
from stage_r45_system import _check_source

TARGET = '5d72c7313feadccc3a2b6e66459ccc9a3e7c9a3cd16c030d1885dc9a64a30645'
COMMAND = ('am broadcast --user all -a hihonor.intent.action.BATTERY_QUICK_CHARGE '
           '-f 0x60000000 --es quick_charge_status "$CUR_CHARGE"')
CHECK = r'''# am 可能只输出入队信息或等待超时并返回 0。仅确认本次广播流程结束。
charge_broadcast() {
    CHARGE_REPLY=$(''' + COMMAND + r''' 2>/dev/null) || return 1
    FINISHED=0
    while IFS= read -r LINE; do
        LINE=${LINE%"$CR"}
        case "$LINE" in
            'Broadcast wait for finish timeout'*) return 1 ;;
            'Broadcast completed: result='*)
                [ "$FINISHED" = 0 ] || return 1
                RESULT=${LINE#*=}
                case "$RESULT" in
                    *', data="'*|*', extras: '*) RESULT=${RESULT%%,*} ;;
                esac
                case "${RESULT#-}" in ''|*[!0-9]*) return 1 ;; esac
                FINISHED=1 ;;
        esac
    done <<EOF
$CHARGE_REPLY
EOF
    [ "$FINISHED" = 1 ]
}

'''
EDITS = (
    ('LAST_CHARGE="0"', '# 服务重启时 SystemUI 可能仍保留上一次快充标记。\nLAST_CHARGE=""'),
    ('sync_charge() {', CHECK + 'sync_charge() {'),
    (COMMAND + ' >/dev/null 2>&1 || return 1', 'charge_broadcast || return 1'),
)


def transform(data):
    result = refresh.patch(data)
    for old, new in EDITS:
        if result.count(old.encode()) != 1:
            raise ValueError('快充显示脚本位置不唯一')
        result = result.replace(old.encode(), new.encode())
    return result


def patch(data):
    result = transform(data)
    _check_source(result, TARGET, PATH)
    return result
