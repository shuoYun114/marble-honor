"""r40 系统分区修复：解除 AGP 低亮度锁 60Hz、清除 560 DPI 残留、补齐默认主题圆角图标与纯净物理切频同步。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from prepare_dsu_r18 import AGP_PATH, replace_tar_entries
from stage_r37_agp_smooth_switch import AGP_PATCHED_SHA256 as AGP_SHA256

LOCAL_PROP_PATH = 'product_h/etc/prop/local.prop'
LOCAL_PROP_SHA256 = '64448ce6206466e06daba9cb524dc264ec5814b29711d4a9a151701fdbe45e4b'

SHADOW_HWT_PATH = 'product_h/region_comm/china/themes/Shadow.hwt'
DEFAULT_THEME_DIR = 'product_h/etc/default_theme'
DEFAULT_ICONS_PATH = 'product_h/etc/default_theme/icons'
REFRESH_SCRIPT_PATH = 'system/bin/marble_refresh_sync.sh'
REFRESH_RC_PATH = 'system/etc/init/marble_refresh_sync.rc'

SYSTEM_LABEL = 'u:object_r:system_file:s0'
MTIME = 1533657660

# 纯净刷新率物理切频守护脚本：仅监听 hw_screen_freq 并驱动 SurfaceFlinger 物理模式，不触碰任何无关系统配置。
REFRESH_SYNC_SCRIPT = '''#!/system/bin/sh
# Marble MagicOS 11 物理刷新率同步服务（仅同步 hw_screen_freq -> SurfaceFlinger 物理模式）
LAST_FREQ=""

while ! service check SurfaceFlinger 2>/dev/null | grep -q "found"; do
    sleep 1
done

while [ "$(getprop sys.boot_completed)" != "1" ]; do
    sleep 1
done

sleep 2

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
    sleep 1
done
'''.encode('utf-8')

# init 配置：
# 1. 在 persist 属性加载完毕且用户尚未启用自定义主题时，首次开机自动释放原厂默认图标包（含圆角遮罩），后续绝不覆盖用户主题。
# 2. 开机完成后拉起纯净物理刷新率同步服务（UID=root + u:r:shell:s0，满足 SurfaceFlinger 1035 权限与 SELinux 约束）。
REFRESH_SYNC_RC = b'''on load_persist_props_action && property:persist.sys.marble.default_icons_seeded= && property:persist.sys.usingtheme=
    mkdir /data/themes/0 0775 system media_rw
    copy /product_h/etc/default_theme/icons /data/themes/0/icons
    chmod 0664 /data/themes/0/icons
    chown system media_rw /data/themes/0/icons
    restorecon_recursive /data/themes/0
    setprop persist.sys.marble.default_icons_seeded 1

service marble_refresh_sync /system/bin/sh /system/bin/marble_refresh_sync.sh
    class late_start
    user root
    group root system
    disabled
    seclabel u:r:shell:s0

on property:sys.boot_completed=1
    start marble_refresh_sync
'''

_AGP_REPLACEMENTS = (
    (b'<Ploy  name ="40" isDynamic="1" lightLimit="1" min="60" max="90"/>',
     b'<Ploy  name ="40" isDynamic="1" lightLimit="0" min="60" max="90"/>'),
    (b'<Ploy  name ="41" isDynamic="1" lightLimit="1" min="60" max="120"/>',
     b'<Ploy  name ="41" isDynamic="1" lightLimit="0" min="60" max="120"/>'),
    (b'<Ploy  name ="46" isDynamic="1" lightLimit="1" min="60" max="90"/>',
     b'<Ploy  name ="46" isDynamic="1" lightLimit="0" min="60" max="90"/>'),
    (b'<Param name="support_screen_mode_change_switch" value="2" ploy_name="4">',
     b'<Param name="support_screen_mode_change_switch" value="0" ploy_name="4">'),
    (b'<Param name="screen_light_config" value="2">',
     b'<Param name="screen_light_config" value="0">'),
)


def patch_agp_light_limit(content: bytes) -> bytes:
    """解除 AGP XML 中基于荣耀非 marble 面板与低亮度的 60Hz 强制降频限制。"""
    digest = sha256(content).hexdigest()
    if digest != AGP_SHA256:
        raise ValueError(f'r37 {AGP_PATH} SHA-256 {digest} does not match {AGP_SHA256}')

    patched = content
    for before, after in _AGP_REPLACEMENTS:
        if patched.count(before) != 1:
            raise ValueError(f'Expected exactly one occurrence of {before.decode()}')
        patched = patched.replace(before, after, 1)

    root = ET.fromstring(patched)
    dynamic = root.find('Params[@name="dynamic_fps_config"]')
    if root.tag != 'Config' or dynamic is None:
        raise ValueError('Malformed dynamic_fps_config after AGP r40 patch')
    for ploy in dynamic.findall('./Param[@name="custom_ploy"]/Ploy'):
        if ploy.get('lightLimit') != '0':
            raise ValueError(f'Ploy {ploy.get("name")} still enables lightLimit')
    light_cfg = dynamic.find('./Param[@name="screen_light_config"]')
    mode_cfg = dynamic.find('./Param[@name="support_screen_mode_change_switch"]')
    if light_cfg is None or light_cfg.get('value') != '0':
        raise ValueError('screen_light_config was not disabled')
    if mode_cfg is None or mode_cfg.get('value') != '0':
        raise ValueError('support_screen_mode_change_switch was not disabled')
    return patched


def patch_product_h_density(content: bytes) -> bytes:
    """将 product_h/etc/prop/local.prop 中残留的 560 DPI 与 real_lcd_density 统一校准为 380 DPI。"""
    digest = sha256(content).hexdigest()
    if digest != LOCAL_PROP_SHA256:
        raise ValueError(f'r37 {LOCAL_PROP_PATH} SHA-256 {digest} does not match {LOCAL_PROP_SHA256}')

    updates = {
        b'ro.sf.lcd_density': (b'560', b'380'),
        b'ro.sf.real_lcd_density': (b'560', b'380'),
    }
    seen = {k: 0 for k in updates}
    output = []
    for line in content.splitlines(keepends=True):
        body = line.rstrip(b'\r\n')
        ending = line[len(body):]
        key, sep, value = body.partition(b'=')
        key_stripped = key.strip()
        if sep and key_stripped in updates:
            old_val, new_val = updates[key_stripped]
            if value != old_val:
                raise ValueError(f'Unexpected value for {key_stripped.decode()}: {value.decode()}')
            seen[key_stripped] += 1
            output.append(key_stripped + b'=' + new_val + ending)
        else:
            output.append(line)

    if any(count != 1 for count in seen.values()):
        raise ValueError(f'Expected 1 occurrence of each density property, got {seen}')
    return b''.join(output)


def extract_default_theme_icons(hwt_bytes: bytes) -> bytes:
    """从原厂 Shadow.hwt 主题包中无损提取 icons 压缩包，并校验内含圆角遮罩。"""
    with ZipFile(BytesIO(hwt_bytes)) as theme_zip:
        icons = theme_zip.read('icons')
    with ZipFile(BytesIO(icons)) as icons_zip:
        required = {'icon_masks/default.png', 'icon_masks/icons_config.xml'}
        missing = required - set(icons_zip.namelist())
        if missing:
            raise ValueError(f'Shadow.hwt icons archive missing required mask entries: {sorted(missing)}')
    return icons


def _add_tar_entry(archive: tarfile.TarFile, name: str, data: bytes | None, mode: int, gid: int) -> None:
    entry = tarfile.TarInfo('./' + name)
    entry.type = tarfile.DIRTYPE if data is None else tarfile.REGTYPE
    entry.mode = mode
    entry.uid = 0
    entry.gid = gid
    entry.size = 0 if data is None else len(data)
    entry.mtime = MTIME
    entry.pax_headers = {'SCHILY.xattr.security.selinux': SYSTEM_LABEL}
    archive.addfile(entry, None if data is None else BytesIO(data))


TRANSFORMS = {
    AGP_PATH: patch_agp_light_limit,
    LOCAL_PROP_PATH: patch_product_h_density,
}

ADDED_DIRS = (DEFAULT_THEME_DIR,)
ADDED_FILES = {
    DEFAULT_ICONS_PATH: (0o644, 0),
    REFRESH_SCRIPT_PATH: (0o755, 2000),
    REFRESH_RC_PATH: (0o644, 0),
}


def stage_system(source_tar: Path, destination_tar: Path, default_icons: bytes) -> None:
    """基于 r37 system TAR 生成 r40 system TAR（修改 AGP 与密度属性，新增默认图标与刷新率同步服务）。"""
    new_paths = set(ADDED_DIRS) | set(ADDED_FILES)
    with TemporaryDirectory(dir=destination_tar.parent) as tmp:
        scratch = Path(tmp) / 'system.tar'
        replace_tar_entries(source_tar, scratch, TRANSFORMS)
        with tarfile.open(scratch, 'r') as check_arc:
            existing = {m.name.removeprefix('./') for m in check_arc}
            overlap = new_paths & existing
            if overlap:
                raise ValueError(f'TAR already contains r40 additions: {sorted(overlap)}')
        with tarfile.open(scratch, 'a', format=tarfile.PAX_FORMAT) as archive:
            _add_tar_entry(archive, DEFAULT_THEME_DIR, None, 0o755, 0)
            _add_tar_entry(archive, DEFAULT_ICONS_PATH, default_icons, 0o644, 0)
            _add_tar_entry(archive, REFRESH_SCRIPT_PATH, REFRESH_SYNC_SCRIPT, 0o755, 2000)
            _add_tar_entry(archive, REFRESH_RC_PATH, REFRESH_SYNC_RC, 0o644, 0)
        scratch.replace(destination_tar)

AGP_PATCHED_SHA256 = 'efe99bf5992c1fc00020ec6ffae3af39f95e1362f4c7ab0687fdbe09df4e9f54'
LOCAL_PROP_PATCHED_SHA256 = '29f823bbc25f6c739612c46f75c3be0c2d0a84897d73adc478e2a2c4a54b8193'
DEFAULT_ICONS_SHA256 = 'db694bd7e59d35470e02e44edcb8be3b823a3fe7afc321213b711b13b2d6c733'
REFRESH_SCRIPT_SHA256 = '98a9945265a95c8d0bf54664eccd5baa27420690a587acb74004bafcba3c0ec3'
REFRESH_RC_SHA256 = 'b8e43c1f300bee2e606fa5136b98f083d41a39d08cfbd760fe0ca44964fbb183'

EXPECTED_MODIFIED_SHA256 = {
    AGP_PATH: AGP_PATCHED_SHA256,
    LOCAL_PROP_PATH: LOCAL_PROP_PATCHED_SHA256,
}

EXPECTED_ADDED_SHA256 = {
    DEFAULT_ICONS_PATH: DEFAULT_ICONS_SHA256,
    REFRESH_SCRIPT_PATH: REFRESH_SCRIPT_SHA256,
    REFRESH_RC_PATH: REFRESH_RC_SHA256,
}
