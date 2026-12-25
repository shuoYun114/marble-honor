"""r46 刷新率与快充同步。"""

from stage_r45_system import REFRESH_SCRIPT_PATH, REFRESH_SCRIPT_R45_SHA256, _check_source, _replace_once

TARGET = 'b87cb91534b60a0a48073068fe6dc91711e4744916e994e442ba3f1fc36c90cb'


def patch_refresh_sync(content: bytes) -> bytes:
    _check_source(content, REFRESH_SCRIPT_R45_SHA256, REFRESH_SCRIPT_PATH)
    # BatteryService 在插拔时更新该属性，读不到或值未知仍走原路径。
    anchor = b'detect_quick_charge() {\n'
    result = _replace_once(
        content, anchor,
        anchor + b'    if [ "$(getprop debug.tracing.plug_type 2>/dev/null)" = 0 ]; then\n'
                 b'        echo 0\n        return\n    fi\n', REFRESH_SCRIPT_PATH,
    )
    # 命令替换已去掉 LF，另去掉 CR，避免每秒再起一个 tr。
    result = _replace_once(result, b'while true; do\n', b"CR=$(printf '\\r')\nwhile true; do\n", REFRESH_SCRIPT_PATH)
    for indent, command in ((b'    ', b'settings get secure hw_screen_freq'),
                            (b'        ', b'getprop msc.agp.screen_default_freq')):
        prefix = indent + b'CUR_FREQ=$(' + command + b' 2>/dev/null'
        old = prefix + b' | tr -d "\r\n")\n'
        new = prefix + b')\n' + indent + b'CUR_FREQ=${CUR_FREQ%"$CR"}\n'
        result = _replace_once(result, old, new, REFRESH_SCRIPT_PATH)
    # 只跳过熄屏时的刷新设置查询，快充和亮屏后的第一轮仍正常工作。
    start = result.index(b'    CUR_FREQ=$(settings get secure hw_screen_freq')
    end = result.index(b'    if [ "$CUR_FREQ" != "$LAST_FREQ" ]; then', start)
    lookup = result[start:end].rstrip(b'\n')
    result = result[:start] + (
        b'    if [ $((TICK % 30)) -ne 0 ] && [ "$(getprop debug.tracing.screen_state 2>/dev/null)" = 1 ]; then\n'
        b'        CUR_FREQ=$LAST_FREQ\n'
        b'    else\n'
        + b'\n'.join(b'    ' + line for line in lookup.split(b'\n'))
        + b'\n    fi\n\n'
    ) + result[end:]
    _check_source(result, TARGET, REFRESH_SCRIPT_PATH)
    return result


PATCHES = {REFRESH_SCRIPT_PATH: (REFRESH_SCRIPT_R45_SHA256, TARGET, patch_refresh_sync)}
