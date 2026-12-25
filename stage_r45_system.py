"""r45 system 分区修复与通用 AI 引擎迁址。"""

from hashlib import sha256
from pathlib import Path
import subprocess
import tarfile

import stage_r44_system
from stage_r40_system import LOCAL_PROP_PATH, SYSTEM_LABEL

AI_MANIFEST_PATH = stage_r44_system.AI_MANIFEST_PATH
SYSTEM_MTIME = stage_r44_system.SYSTEM_MTIME

LOCAL_PROP_R44_SHA256 = 'fe77fa3ebadf701f32894f7c7d64a044054fda44ea81d1a1bdce39ac186367b8'
DUAL_SENSOR_PATH = 'product_h/etc/xml/lcd/DualSensorConfig.xml'
DUAL_SENSOR_R44_SHA256 = '67e769886c7fdeea54d3f4adb98f306c3ffcffbd63f9c5b47e688c2d41a48295'
REFRESH_SCRIPT_PATH = 'system/bin/marble_refresh_sync.sh'
REFRESH_SCRIPT_R44_SHA256 = 'e328a3f759446565a965232b5ed7d0e14d59981c4480e3d1af2cf2779480aaa3'

OLD_AI_PREFIX = 'product_h/region_comm/china/app/'
NEW_AI_PREFIX = 'product_h/app/'


def _replace_once(content: bytes, old: bytes, new: bytes, label: str) -> bytes:
    """断言单次匹配后执行字节替换。"""
    count = content.count(old)
    if count != 1:
        raise ValueError(f'{label} expected once, got {count}')
    return content.replace(old, new, 1)


def _check_source(content: bytes, expected: str, label: str) -> None:
    """校验输入文件的发布版哈希。"""
    digest = sha256(content).hexdigest()
    if digest != expected:
        raise ValueError(f'{label} SHA-256 {digest} does not match pin {expected}')


def patch_local_prop_r45(content: bytes) -> bytes:
    """将 r44 local.prop 修正为 r45 显示、芯片和 NFC 配置。"""
    _check_source(content, LOCAL_PROP_R44_SHA256, 'local.prop')
    if b'nfc.node=' in content or b'msc.config.nfc_on=' in content:
        raise ValueError('r44 local.prop unexpectedly contains NFC enable properties')
    replacements = (
        (b'ro.sf.lcd_density=375\n', b'ro.sf.lcd_density=459\n'),
        (b'ro.sf.real_lcd_density=375\n', b'ro.sf.real_lcd_density=459\n'),
        (b'msc.config.notch_size=56,94,512,28\n', b'msc.config.notch_size=56,82,512,16\n'),
        (b'ro.config.sysui.keyguard_support_transparent_mode=0\n', b''),
        ('ro.config.cpu_info_display=骁龙®8至尊版移动平台\n'.encode('utf-8'), 'ro.config.cpu_info_display=第二代骁龙®7+ 移动平台\n'.encode('utf-8')),
        (b'msc.config.comm_mgmt_chip=HONOR C1+\n', b''),
        (b'msc.config.power_management_chip=HONOR E2\n', b''),
        (b'msc.config.nfc_def_route=1\n', b'msc.config.nfc_def_route=1\nnfc.node=/dev/nq-nci\nmsc.config.nfc_on=true\n'),
    )
    updated = content
    for old, new in replacements:
        updated = _replace_once(updated, old, new, 'local.prop entry')
    if sha256(updated).hexdigest() != LOCAL_PROP_R45_SHA256:
        raise ValueError('Patched local.prop SHA-256 does not match r45 release pin')
    return updated


def patch_dual_sensor_r45(content: bytes) -> bytes:
    """将自动和手动亮度控制器切换为面板默认策略并保留 CRLF。"""
    _check_source(content, DUAL_SENSOR_R44_SHA256, 'DualSensorConfig.xml')
    replacements = (
        (b'    <HwNormalizedAutomaticBrightnessController>2</HwNormalizedAutomaticBrightnessController>\r\n', b'    <HwNormalizedAutomaticBrightnessController>-1</HwNormalizedAutomaticBrightnessController>\r\n'),
        (b'    <HwNormalizedManualBrightnessController>2</HwNormalizedManualBrightnessController>\r\n', b'    <HwNormalizedManualBrightnessController>-1</HwNormalizedManualBrightnessController>\r\n'),
    )
    updated = content
    for old, new in replacements:
        updated = _replace_once(updated, old, new, 'DualSensorConfig.xml entry')
    if sha256(updated).hexdigest() != DUAL_SENSOR_R45_SHA256:
        raise ValueError('Patched DualSensorConfig.xml SHA-256 does not match r45 release pin')
    return updated


_DEFAULTS = '''# r45 首次启动默认放行仅充电模式下 USB 调试与 YOYO 语音主开关（仅初始化一次，不覆盖用户手动设置）
if [ "$(getprop persist.sys.marble.r45_defaults_seeded 2>/dev/null)" != "1" ]; then
    settings put global allow_charging_adb 1 >/dev/null 2>&1
    setprop persist.sys.magicvoice.ai_voice_control_feature_main_switch 1 >/dev/null 2>&1
    setprop persist.sys.marble.r45_defaults_seeded 1 >/dev/null 2>&1
fi
'''.encode('utf-8')

_CHARGE_BLOCK_OLD = '''    # 每 2 秒轮询一次充电状态，仅在快充档位变化时发送荣耀原生广播（低功耗零刷屏）
    if [ $((TICK % 2)) -eq 0 ]; then
        CUR_CHARGE=$(detect_quick_charge)
        if [ -n "$CUR_CHARGE" ] && [ "$CUR_CHARGE" != "$LAST_CHARGE" ]; then
            LAST_CHARGE="$CUR_CHARGE"
            am broadcast --user all -a hihonor.intent.action.BATTERY_QUICK_CHARGE -f 0x60000000 --es quick_charge_status "$CUR_CHARGE" >/dev/null 2>&1
        fi
    fi
'''.encode('utf-8')
_CHARGE_BLOCK_NEW = '''    # 每 2 秒轮询一次充电状态；档位变化立即广播，快充期间每 6 秒保活重发防止被 HwBatteryService 重置冲掉
    if [ $((TICK % 2)) -eq 0 ]; then
        CUR_CHARGE=$(detect_quick_charge)
        if [ -n "$CUR_CHARGE" ]; then
            if [ "$CUR_CHARGE" != "$LAST_CHARGE" ]; then
                LAST_CHARGE="$CUR_CHARGE"
                am broadcast --user all -a hihonor.intent.action.BATTERY_QUICK_CHARGE -f 0x60000000 --es quick_charge_status "$CUR_CHARGE" >/dev/null 2>&1
            elif [ "$CUR_CHARGE" != "0" ] && [ $((TICK % 6)) -eq 0 ]; then
                am broadcast --user all -a hihonor.intent.action.BATTERY_QUICK_CHARGE -f 0x60000000 --es quick_charge_status "$CUR_CHARGE" >/dev/null 2>&1
            fi
        fi
    fi
'''.encode('utf-8')


def patch_refresh_sync_r45(content: bytes) -> bytes:
    """增强刷新同步脚本的首次默认开关和快充保活广播。"""
    _check_source(content, REFRESH_SCRIPT_R44_SHA256, 'marble_refresh_sync.sh')
    anchor = b'sleep 2\n\ndetect_quick_charge()'
    if content.count(anchor) != 1:
        raise ValueError('Refresh script initialization anchor expected once')
    updated = content.replace(anchor, b'sleep 2\n\n' + _DEFAULTS + b'\ndetect_quick_charge()', 1)
    updated = _replace_once(updated, _CHARGE_BLOCK_OLD, _CHARGE_BLOCK_NEW, 'Refresh script charge block')
    if sha256(updated).hexdigest() != REFRESH_SCRIPT_R45_SHA256:
        raise ValueError('Patched refresh script SHA-256 does not match r45 release pin')
    return updated


LOCAL_PROP_R45_SHA256 = 'cca2c6c55142bb02c625e24ef2c28768cd2c6b458ae92a8369986525c96da01b'
DUAL_SENSOR_R45_SHA256 = '4d71a067bf3ddad936b35bbcef61dc34b9198f2185a17a61a803e01b4e8fec4e'
REFRESH_SCRIPT_R45_SHA256 = '0e7fa4551e171ecf767fdeb861d08b35c30ebe2e4dfd9c98f9b3d41ce35b1e94'

TRANSFORMS = {
    LOCAL_PROP_PATH: patch_local_prop_r45,
    DUAL_SENSOR_PATH: patch_dual_sensor_r45,
    REFRESH_SCRIPT_PATH: patch_refresh_sync_r45,
}
EXPECTED_MODIFIED_SHA256 = {
    LOCAL_PROP_PATH: LOCAL_PROP_R45_SHA256,
    DUAL_SENSOR_PATH: DUAL_SENSOR_R45_SHA256,
    REFRESH_SCRIPT_PATH: REFRESH_SCRIPT_R45_SHA256,
}


def relocated_ai_manifest(manifest_path: Path = AI_MANIFEST_PATH) -> dict:
    """校验并生成通用 AI 引擎从区域目录迁移到 product_h/app 的清单。"""
    manifest = stage_r44_system.load_ai_manifest(manifest_path)
    for path in manifest['dirs'] + list(manifest['files']):
        if not path.startswith(OLD_AI_PREFIX):
            raise ValueError(f'AI manifest path is outside old prefix: {path}')
    added_dirs = [path.replace(OLD_AI_PREFIX, NEW_AI_PREFIX, 1) for path in manifest['dirs']]
    added_files = {}
    for path, meta in manifest['files'].items():
        new_path = path.replace(OLD_AI_PREFIX, NEW_AI_PREFIX, 1)
        added_files[new_path] = {
            'src_rel': path.removeprefix('product_h/'),
            'size': meta['size'],
            'sha256': meta['sha256'],
        }
    return {
        'removed_dirs': list(manifest['dirs']),
        'removed_files': dict(manifest['files']),
        'added_dirs': added_dirs,
        'added_files': added_files,
    }


def append_relocated_ai_engines_to_tar(
    archive: tarfile.TarFile,
    honor_product_h_root: Path,
    manifest_path: Path = AI_MANIFEST_PATH,
) -> tuple[list[str], dict[str, str]]:
    """流式校验并写入迁移后的通用 AI 引擎目录和文件。"""
    relocated = relocated_ai_manifest(manifest_path)
    for path in relocated['added_dirs']:
        info = tarfile.TarInfo(name=f'./{path}')
        info.type = tarfile.DIRTYPE
        info.mode = 0o755
        info.uid = info.gid = 0
        info.uname = info.gname = 'root'
        info.mtime = SYSTEM_MTIME
        info.pax_headers = {'SCHILY.xattr.security.selinux': SYSTEM_LABEL}
        archive.addfile(info)
    added_hashes = {}
    for path in sorted(relocated['added_files']):
        meta = relocated['added_files'][path]
        source = honor_product_h_root / meta['src_rel']
        if not source.is_file():
            raise FileNotFoundError(f'Missing source AI engine file: {source}')
        if source.stat().st_size != meta['size']:
            raise ValueError(f'Size mismatch at {path}')
        digest = sha256()
        with source.open('rb') as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                digest.update(chunk)
        actual = digest.hexdigest()
        if actual != meta['sha256']:
            raise ValueError(f'SHA-256 mismatch at {path}: {actual} != {meta["sha256"]}')
        info = tarfile.TarInfo(name=f'./{path}')
        info.type = tarfile.REGTYPE
        info.mode = 0o644
        info.uid = info.gid = 0
        info.uname = info.gname = 'root'
        info.mtime = SYSTEM_MTIME
        info.size = meta['size']
        info.pax_headers = {'SCHILY.xattr.security.selinux': SYSTEM_LABEL}
        with source.open('rb') as handle:
            archive.addfile(info, handle)
        added_hashes[path] = actual
    return relocated['added_dirs'], added_hashes
