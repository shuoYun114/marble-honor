"""r61 glass 后设置国行默认值。china/prop/local.prop 没有这些键。
真机 msc.sys.custPath 指向 product_h/def/default，同步修正该目录下的语言和地区。
不改厂商、持久语言、SIM 国家或定位授权。msc.sys.country 是可写属性，运行时可被重设。
限定只读诊断：r59 HnStartupGuide 的 page.p5.getLayoutResource 在 isInternalorNoGMS
为真时返回 page_user_improvement_abroad (0x7f0c00cb)。res/_Z.xml 第 46 行将
next_btn (0x7f0901f4) 定义为 AutofitTextView，p5.initViews 在偏移 0x1f 强转为
phone.hwbutton.widget.HwButton，与异常一致。地区修改不保证绕开该分支，保留原签名。
"""
import marble_glass as glass
from stage_r45_system import _check_source, _replace_once

PROP = glass.PROP
SCRIPT = 'system/bin/marble_refresh_sync.sh'
SOURCE = '3756e9849b769fdeacdd7ade532df480323ce0a560c8772b5a90297018904ab4'
TARGET = 'fb29fef07677d3c42d6ab4abcd0808396358127fb0cc3ba235b0d561a3535b93'
SCRIPT_TARGET = 'fa64f822e85f5c106b138d409bc6226dabb62b825f1a448b853b719f45d8eeb0'
FALLBACK = 'product_h/def/default/prop/local.prop'
RC = 'system/etc/init/init.honor.os.common.rc'
FALLBACK_SOURCE = 'e643581a5084278c68dcdf48c04bbe91838efc02de89d946052b7bbdab32e670'
RC_SOURCE = '06bad4c731cd5ee5d46b3f6da7af422471e3999d22be1c0a10e1e54780c12cd9'
TARGETS = {
    PROP: TARGET, SCRIPT: SCRIPT_TARGET,
    FALLBACK: '7cec9c22f6552c826e8bad83ec85c800e2a2b708adb43000bcba63a948a5f10a',
    RC: '71235ccb92461f549e6e8477b1cab09ff86375893903240151a6329c98071b48',
}
LOCALE = b"""ro.product.locale=zh-CN
ro.product.locale.language=zh
ro.product.locale.region=CN
msc.sys.country=cn
log.tag.MarbleHook=I
log.tag.MarbleHookRuntime=I
log.tag.MarbleBuiltin=I
log.tag.SYHX-NfcRoute=I
"""

# 复用 boot_completed 后的 shell 服务及已有 settings global 权限，无新增 rc 或策略。
# 旧版标记为 1 时，桌面已把 hiassistant_enabled_0 初始化成 0。只迁移一次。
AI = b"""marble_ai_init() {
    case "$(settings get global marble_ai_init_done)" in
        null|1) ;;
        *) return ;;
    esac
    if [ "$(settings get global intelliability_enabled)" = null ]; then
        settings put global intelliability_enabled 1 || return
    fi
    case "$(settings get global hiassistant_enabled_0)" in
        null|0) settings put global hiassistant_enabled_0 1 || return ;;
        1) ;;
        *) return ;;
    esac
    settings put global marble_ai_init_done 2
}
marble_ai_init

# r63 ISub.Stub transaction 31 = setDefaultDataSubId(int).
marble_restore_data_card() {
    [ "$(settings get global multi_sim_data_call)" = null ] || return 0
    slot=$(settings get system switch_dual_card_slots)
    case "$slot" in 0|1) ;; *) return ;; esac
    case "$(settings get global user_datacall_sub)" in null|"$slot") ;; *) return ;; esac
    sub=""
    ready=""
    loaded=""
    default_data=""
    while IFS= read -r line; do
        case "$line" in
            "  Logical SIM slot $slot: subId="*) sub=${line##*=} ;;
            "mSimState[$slot]=LOADED") ready=1 ;;
            areAllSubscriptionsLoaded=true) loaded=1 ;;
            defaultDataSubId=*) default_data=${line#*=} ;;
        esac
    done <<EOF_SUB
$(dumpsys isub)
EOF_SUB
    case "$sub" in ""|0|*[!0-9]*) return ;; esac
    [ "$ready:$loaded:$default_data" = "1:1:-1" ] || return 0
    service call isub 31 i32 "$sub" >/dev/null
}
marble_restore_data_card

"""


def apply(tree, nodes=None):
    prop = (tree / PROP).read_bytes()
    script = (tree / SCRIPT).read_bytes()
    _check_source(prop, glass.TARGET, PROP)
    _check_source(script, SOURCE, SCRIPT)
    prop = _replace_once(prop, b'ro.product.locale=en-US\n', LOCALE, PROP)
    # 仅在主服务执行一次，跳过 charge 分支与刷新率轮询。
    anchor = b'while true; do\n    if READY='
    script = _replace_once(script, anchor, AI + anchor, SCRIPT)
    local = (tree / FALLBACK).read_bytes()
    rc = (tree / RC).read_bytes()
    _check_source(local, FALLBACK_SOURCE, FALLBACK)
    _check_source(rc, RC_SOURCE, RC)
    local = _replace_once(local, b'ro.product.locale.language=en', b'ro.product.locale.language=zh', FALLBACK)
    local = _replace_once(local, b'ro.product.locale.region=US', b'ro.product.locale.region=CN', FALLBACK)
    trigger = b'on post-fs-data && property:msc.sys.vendorcountry.exist=false\n'
    rc = _replace_once(rc, trigger, trigger + b'    setprop msc.sys.country cn\n', RC)
    for path, data in ((PROP, prop), (SCRIPT, script), (FALLBACK, local), (RC, rc)):
        _check_source(data, TARGETS[path], path)
        (tree / path).write_bytes(data)
        if nodes is not None:
            nodes[path] = nodes[path][0], len(data)
