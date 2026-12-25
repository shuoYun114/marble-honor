'''r43 system 分区修复：补齐 com.hihonor.nfc 共享库声明（修复 com.android.se），并升级同步脚本支持荣耀快充/超级快充状态桥接。'''

from hashlib import sha256
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory

from prepare_dsu_r18 import replace_tar_entries
from stage_r40_system import (
    REFRESH_SCRIPT_PATH,
    REFRESH_SCRIPT_SHA256 as R40_REFRESH_SCRIPT_SHA256,
    SYSTEM_LABEL,
    _add_tar_entry,
)

HONOR_NFC_JAR_PATH = 'system/framework/com.hihonor.nfc.jar'
HONOR_NFC_PERM_PATH = 'system/etc/permissions/com.hihonor.nfc.xml'

HONOR_NFC_PERM_XML = (
    b'<?xml version="1.0" encoding="utf-8"?>\n'
    b'<permissions>\n'
    b'    <library name="com.hihonor.nfc"\n'
    b'        file="/system/framework/com.hihonor.nfc.jar" />\n'
    b'</permissions>\n'
)

# 升级版同步守护脚本：
# 1. 完整保留 r40 物理 60/90/120Hz 刷新率同步（hw_screen_freq -> SurfaceFlinger 1035）
# 2. 新增零风险快充状态桥接：仅经标准 dumpsys battery 读取实时充电功率（零 SELinux AVC 拒绝），
#    在状态变化时向 SystemUI 发送荣耀原生 hihonor.intent.action.BATTERY_QUICK_CHARGE 广播
#    （0=普通，2=快充 >=15W，3=超级快充 >=27W），原生触发状态栏双闪电、AOD 与锁屏超级快充动画。
REFRESH_SYNC_SCRIPT_R43 = '''#!/system/bin/sh
# Marble MagicOS 11 物理刷新率与快充显示同步服务
LAST_FREQ=""
LAST_CHARGE="0"
TICK=0

while ! service check SurfaceFlinger 2>/dev/null | grep -q "found"; do
    sleep 1
done

while [ "$(getprop sys.boot_completed)" != "1" ]; do
    sleep 1
done

sleep 2

detect_quick_charge() {
    DUMP=$(dumpsys battery 2>/dev/null)
    [ -z "$DUMP" ] && echo "0" && return

    AC=""
    USB=""
    STATUS=""
    MAX_CUR=""
    MAX_VOL=""
    CR=$(printf '\r')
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

    if [ "$AC" != "true" ] && [ "$USB" != "true" ]; then
        echo "0"
        return
    fi
    if [ "$STATUS" != "2" ] && [ "$STATUS" != "5" ]; then
        echo "0"
        return
    fi

    case "$MAX_CUR" in ''|*[!0-9]*) MAX_CUR=0 ;; esac
    case "$MAX_VOL" in ''|*[!0-9]*) MAX_VOL=0 ;; esac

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

while true; do
    CUR_FREQ=$(settings get secure hw_screen_freq 2>/dev/null | tr -d "\r\n")
    if [ -z "$CUR_FREQ" ] || [ "$CUR_FREQ" = "null" ]; then
        CUR_FREQ=$(getprop msc.agp.screen_default_freq 2>/dev/null | tr -d "\r\n")
    fi
    if [ -z "$CUR_FREQ" ]; then
        CUR_FREQ=2
    fi

    if [ "$CUR_FREQ" != "$LAST_FREQ" ]; then
        LAST_FREQ="$CUR_FREQ"
        case "$CUR_FREQ" in
            0)
                # 标准 60Hz -> sfMode 0
                service call SurfaceFlinger 1035 i32 0 >/dev/null 2>&1
                settings put system min_refresh_rate 60.0 >/dev/null 2>&1
                settings put system peak_refresh_rate 60.0 >/dev/null 2>&1
                ;;
            3)
                # 中档 90Hz -> sfMode 2
                service call SurfaceFlinger 1035 i32 2 >/dev/null 2>&1
                settings put system min_refresh_rate 90.0 >/dev/null 2>&1
                settings put system peak_refresh_rate 90.0 >/dev/null 2>&1
                ;;
            1)
                # 高刷 120Hz -> sfMode 1
                service call SurfaceFlinger 1035 i32 1 >/dev/null 2>&1
                settings put system min_refresh_rate 120.0 >/dev/null 2>&1
                settings put system peak_refresh_rate 120.0 >/dev/null 2>&1
                ;;
            *)
                # 智能档（2）-> 切至物理 120Hz 模式（sfMode 1）避免低亮度锁死 60Hz
                service call SurfaceFlinger 1035 i32 1 >/dev/null 2>&1
                settings put system min_refresh_rate 60.0 >/dev/null 2>&1
                settings put system peak_refresh_rate 120.0 >/dev/null 2>&1
                ;;
        esac
    fi

    # 每 2 秒轮询一次充电状态，仅在快充档位变化时发送荣耀原生广播（低功耗零刷屏）
    if [ $((TICK % 2)) -eq 0 ]; then
        CUR_CHARGE=$(detect_quick_charge)
        if [ -n "$CUR_CHARGE" ] && [ "$CUR_CHARGE" != "$LAST_CHARGE" ]; then
            LAST_CHARGE="$CUR_CHARGE"
            am broadcast --user all -a hihonor.intent.action.BATTERY_QUICK_CHARGE -f 0x60000000 --es quick_charge_status "$CUR_CHARGE" >/dev/null 2>&1
        fi
    fi
    TICK=$((TICK + 1))

    sleep 1
done
'''.encode('utf-8')


def patch_refresh_script_r43(content: bytes) -> bytes:
    '''升级 r40/r42 marble_refresh_sync.sh，在保留物理切频的前提下新增快充显示状态桥接。'''
    digest = sha256(content).hexdigest()
    if digest != R40_REFRESH_SCRIPT_SHA256:
        raise ValueError(f'r42 {REFRESH_SCRIPT_PATH} SHA-256 {digest} does not match {R40_REFRESH_SCRIPT_SHA256}')
    return REFRESH_SYNC_SCRIPT_R43


HONOR_NFC_PERM_SHA256 = sha256(HONOR_NFC_PERM_XML).hexdigest()
REFRESH_SCRIPT_R43_SHA256 = sha256(REFRESH_SYNC_SCRIPT_R43).hexdigest()

TRANSFORMS = {
    REFRESH_SCRIPT_PATH: patch_refresh_script_r43,
}

ADDED_FILES = {
    HONOR_NFC_PERM_PATH: (0o644, 0),
}

EXPECTED_MODIFIED_SHA256 = {
    REFRESH_SCRIPT_PATH: REFRESH_SCRIPT_R43_SHA256,
}

EXPECTED_ADDED_SHA256 = {
    HONOR_NFC_PERM_PATH: HONOR_NFC_PERM_SHA256,
}


def stage_system(source_tar: Path, destination_tar: Path) -> None:
    '''基于 r42 system TAR 生成 r43 system TAR（升级同步脚本并新增 com.hihonor.nfc.xml）。'''
    with TemporaryDirectory(dir=destination_tar.parent) as tmp:
        scratch = Path(tmp) / 'system.tar'
        replace_tar_entries(source_tar, scratch, TRANSFORMS)
        with tarfile.open(scratch, 'r') as check_arc:
            existing = {member.name.removeprefix('./') for member in check_arc}
            if HONOR_NFC_JAR_PATH not in existing:
                raise ValueError(f'Base TAR missing required framework jar {HONOR_NFC_JAR_PATH}')
            if HONOR_NFC_PERM_PATH in existing:
                raise ValueError(f'Base TAR already contains {HONOR_NFC_PERM_PATH}')
        with tarfile.open(scratch, 'a', format=tarfile.PAX_FORMAT) as archive:
            _add_tar_entry(archive, HONOR_NFC_PERM_PATH, HONOR_NFC_PERM_XML, 0o644, 0)
        scratch.replace(destination_tar)
