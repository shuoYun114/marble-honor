"""r41 system 分区修复：校准 375 DPI、修复侧边指纹屏下误判、补齐默认主题 description.xml。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from prepare_dsu_r18 import replace_tar_entries
from stage_r40_system import (
    DEFAULT_ICONS_PATH,
    DEFAULT_THEME_DIR,
    LOCAL_PROP_PATCHED_SHA256 as R40_LOCAL_PROP_SHA256,
    LOCAL_PROP_PATH,
    MTIME,
    REFRESH_RC_PATH,
    REFRESH_RC_SHA256 as R40_REFRESH_RC_SHA256,
    SHADOW_HWT_PATH,
    SYSTEM_LABEL,
    _add_tar_entry,
)

DEFAULT_DESC_PATH = f'{DEFAULT_THEME_DIR}/description.xml'

# r41 刷新率同步与默认主题补齐 rc：保留 r40 全部能力，并兼容覆盖升级用户补齐 description.xml（绝不覆盖自定义主题）
REFRESH_SYNC_RC_R41 = b"""on load_persist_props_action && property:persist.sys.marble.default_icons_seeded= && property:persist.sys.usingtheme=
    mkdir /data/themes/0 0775 system media_rw
    copy /product_h/etc/default_theme/icons /data/themes/0/icons
    chmod 0664 /data/themes/0/icons
    chown system media_rw /data/themes/0/icons
    restorecon_recursive /data/themes/0
    setprop persist.sys.marble.default_icons_seeded 1

on load_persist_props_action && property:persist.sys.marble.default_theme_desc_seeded= && property:persist.sys.usingtheme=
    mkdir /data/themes/0 0775 system media_rw
    copy /product_h/etc/default_theme/description.xml /data/themes/0/description.xml
    chmod 0664 /data/themes/0/description.xml
    chown system media_rw /data/themes/0/description.xml
    restorecon_recursive /data/themes/0
    setprop persist.sys.marble.default_theme_desc_seeded 1

service marble_refresh_sync /system/bin/sh /system/bin/marble_refresh_sync.sh
    class late_start
    user root
    group root system
    disabled
    seclabel u:r:shell:s0

on property:sys.boot_completed=1
    start marble_refresh_sync
"""


def patch_local_prop_r41(content: bytes) -> bytes:
    """在 r40 product_h/etc/prop/local.prop 基础上：统一 375 DPI 并修复侧边指纹屏下误判。"""
    digest = sha256(content).hexdigest()
    if digest != R40_LOCAL_PROP_SHA256:
        raise ValueError(f'r40 {LOCAL_PROP_PATH} SHA-256 {digest} does not match {R40_LOCAL_PROP_SHA256}')

    updates = {
        b'ro.sf.lcd_density': (b'380', b'375'),
        b'ro.sf.real_lcd_density': (b'380', b'375'),
        # 8,1,0,0 会强行写入超声波屏下指纹（mTypeDetails=772），导致侧边指纹能录入不能锁屏解锁；
        # 改为 0,1,0,0（非屏下外置电容指纹 + 支持息屏解锁），并显式声明 hardwareType=0（屏外指纹）。
        b'msc.config.fp_type': (b'8,1,0,0', b'0,1,0,0'),
    }
    hw_type_key = b'persist.sys.fingerprint.hardwareType'
    seen = {k: 0 for k in updates}
    output = []
    for line in content.splitlines(keepends=True):
        body = line.rstrip(b'\r\n')
        ending = line[len(body):]
        key, sep, value = body.partition(b'=')
        key_stripped = key.strip()
        if sep and key_stripped == hw_type_key:
            raise ValueError(f'Unexpected pre-existing {hw_type_key.decode()} in {LOCAL_PROP_PATH}')
        if sep and key_stripped in updates:
            old_val, new_val = updates[key_stripped]
            if value != old_val:
                raise ValueError(f'Unexpected value for {key_stripped.decode()}: {value.decode()}')
            seen[key_stripped] += 1
            output.append(key_stripped + b'=' + new_val + ending)
            if key_stripped == b'msc.config.fp_type':
                output.append(hw_type_key + b'=0' + ending)
        else:
            output.append(line)

    if any(count != 1 for count in seen.values()):
        raise ValueError(f'Expected 1 occurrence of each r41 property, got {seen}')
    return b''.join(output)


def patch_refresh_rc_r41(content: bytes) -> bytes:
    """升级 r40 marble_refresh_sync.rc 以支持首次/覆盖升级时安全补齐 description.xml。"""
    digest = sha256(content).hexdigest()
    if digest != R40_REFRESH_RC_SHA256:
        raise ValueError(f'r40 {REFRESH_RC_PATH} SHA-256 {digest} does not match {R40_REFRESH_RC_SHA256}')
    return REFRESH_SYNC_RC_R41


def extract_default_theme_description(hwt_bytes: bytes) -> bytes:
    """从原厂 Shadow.hwt 主题包中无损提取 description.xml 并校验为有效 HwTheme XML。"""
    with ZipFile(BytesIO(hwt_bytes)) as theme_zip:
        desc = theme_zip.read('description.xml')
    # 剥离 UTF-8 BOM 后做结构校验，输出仍保持原厂字节无损
    text = desc.decode('utf-8-sig')
    root = ET.fromstring(text)
    if root.tag != 'HwTheme' or root.find('title') is None or root.find('version') is None:
        raise ValueError('Shadow.hwt description.xml lacks required HwTheme title/version tags')
    return desc


TRANSFORMS = {
    LOCAL_PROP_PATH: patch_local_prop_r41,
    REFRESH_RC_PATH: patch_refresh_rc_r41,
}

ADDED_FILES = {
    DEFAULT_DESC_PATH: (0o644, 0),
}


def stage_system(source_tar: Path, destination_tar: Path, default_description: bytes) -> None:
    """基于 r40 system TAR 生成 r41 system TAR（修改 local.prop 与 rc，新增 description.xml）。"""
    with TemporaryDirectory(dir=destination_tar.parent) as tmp:
        scratch = Path(tmp) / 'system.tar'
        replace_tar_entries(source_tar, scratch, TRANSFORMS)
        with tarfile.open(scratch, 'r') as check_arc:
            existing = {m.name.removeprefix('./') for m in check_arc}
            if DEFAULT_DESC_PATH in existing:
                raise ValueError(f'TAR already contains {DEFAULT_DESC_PATH}')
            if DEFAULT_THEME_DIR not in existing or DEFAULT_ICONS_PATH not in existing:
                raise ValueError('Base r40 TAR missing default_theme directory or icons')
        with tarfile.open(scratch, 'a', format=tarfile.PAX_FORMAT) as archive:
            _add_tar_entry(archive, DEFAULT_DESC_PATH, default_description, 0o644, 0)
        scratch.replace(destination_tar)


LOCAL_PROP_PATCHED_SHA256 = 'c3edb72a075993ffd813146429a4325898a7ef85bc369b027d6860e88ce13f7e'
REFRESH_RC_PATCHED_SHA256 = '8dd98ee677a6d9ac558a0e413fe70ff31070e7570f77c0397dc8d23d68759edd'
DEFAULT_DESC_SHA256 = 'e5358c41234b15615a920374c3bbdddcd5978c611e0734d8c6d78fc23368e985'

EXPECTED_MODIFIED_SHA256 = {
    LOCAL_PROP_PATH: LOCAL_PROP_PATCHED_SHA256,
    REFRESH_RC_PATH: REFRESH_RC_PATCHED_SHA256,
}

EXPECTED_ADDED_SHA256 = {
    DEFAULT_DESC_PATH: DEFAULT_DESC_SHA256,
}
