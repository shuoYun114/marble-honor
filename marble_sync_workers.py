"""从 r54 的同一份脚本启动两条独立轮询，隔离 am 阻塞与显示服务重启。"""
from marble_charge_reply import PATH, TARGET as SOURCE
from stage_r40_system import REFRESH_RC_PATH as RC
from stage_r45_system import _check_source, _replace_once

RC_SOURCE = '8dd98ee677a6d9ac558a0e413fe70ff31070e7570f77c0397dc8d23d68759edd'
TARGET = '6b0346947b27616a923ed97aa8f433e4060d6a55a03582c27c411134cd00584c'
RC_TARGET = '715efa0336cb1d947060816c46cbd0ba8b912659d40142904d689ab1b0f476e5'

# init 单独管理生命周期。两项任务仍使用相同的系统脚本和权限，避免后台子进程被遗留。
CHARGE = b'''service marble_charge_sync /system/bin/sh /system/bin/marble_refresh_sync.sh charge
    class late_start
    user root
    group root system
    disabled
    seclabel u:r:shell:s0

'''
START = b'''on property:sys.boot_completed=1
    start marble_refresh_sync
'''


def split_script(data):
    _check_source(data, SOURCE, PATH)
    # 将各自的就绪条件与循环放在同一个分支中，初始化默认设置只由原服务执行一次。
    setup = data.index(b'while true; do')
    boot = data.index(b'while [ "$(getprop sys.boot_completed)"')
    defaults = data.index(b'# r45 ')
    detect = data.index(b'detect_quick_charge() {')
    refresh = data.index(b'# SettingsProvider')
    am = data.index(b'# am ')
    delays = data.index('# 两路独立'.encode())
    freq_delay = data.index(b'FREQ_NEXT=0\n')
    charge_delay = data.index(b'CHARGE_NEXT=0\n')
    due = data.index(b'refresh_due() {')
    loop = data.index(b'while true; do', due)
    freq_end = data.index('    # 保留 2 秒'.encode(), loop)
    charge_start = data.index(b'        PLUG=', freq_end)
    end = data.index(b'    fi\n    TICK=', charge_start)
    header = data[:setup] + b'case "${1-}" in\n    ""|charge) ;;\n    *) exit 2 ;;\nesac\n\n'
    # 保留原命令与退避计算。每次直接休眠两秒，不在奇数轮唤醒充电进程。
    charge_body = data[charge_start:end]
    charge_body = b''.join(line[4:] for line in charge_body.splitlines(keepends=True))
    charge = (data[detect:refresh] + data[am:delays] + data[charge_delay:due] +
              b'while true; do\n' + charge_body + b'    TICK=$((TICK + 2))\n    sleep 2\ndone\n')
    freq = (data[setup:boot] + data[defaults:detect] + data[refresh:am] + data[freq_delay:charge_delay] +
            data[due:freq_end] + data[end + len(b'    fi\n'):])
    # 保持原行首，保留 here-document 的列首结束符，避免缩进影响电池或刷新率回读。
    return (header + data[boot:defaults] + b'if [ "${1-}" = charge ]; then\n' + charge + b'else\n' + freq + b'fi\n')


def split_rc(data):
    _check_source(data, RC_SOURCE, RC)
    return _replace_once(data, START, CHARGE + START + b'    start marble_charge_sync\n', RC)


def patch(data):
    result = split_script(data)
    _check_source(result, TARGET, PATH)
    return result


def patch_rc(data):
    result = split_rc(data)
    _check_source(result, RC_TARGET, RC)
    return result
