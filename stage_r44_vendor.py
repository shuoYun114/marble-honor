"""r44 vendor 分区修复：启用红米原厂杜比全景声总开关，并补齐红米 Note 12 Turbo 全套 8 项标准传感器硬件特征声明。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from prepare_dsu_r18 import replace_tar_entries

VENDOR_CONFIGS_LABEL = 'u:object_r:vendor_configs_file:s0'
VENDOR_FILE_LABEL = 'u:object_r:vendor_file:s0'

PROP_PATH = 'build.prop'
PROP_R40_SHA256 = '25936cab43fbd500242566df9299d96e87ab061927a712c0d640d81e1b1d77ff'
PROP_PATCHED_SHA256 = 'a2af4a0a2ecc8778b3b03488b617cad22f78e777f90600b5e87e041f996eaf10'

# 红米 Note 12 Turbo（marble / SM7475）真实硬件与高通 SSC 传感器清单（绝不虚报气压计等无硬件传感器）：
# - lsm6dso / bmi26x: 加速度计 + 陀螺仪
# - qmc6308: 电子罗盘 / 磁力计
# - tcs3701: 屏下环境光传感器
# - sx933x + SSC 融合: 距离传感器
# - 高通 SSC 计步与高精度算法: 计步器 + 步行检测器 + 高精度传感器
SENSOR_FEATURES = (
    'accelerometer',
    'compass',
    'gyroscope',
    'light',
    'proximity',
    'stepcounter',
    'stepdetector',
    'hifi_sensors',
)


def _build_sensor_permission_xml(sensor: str) -> bytes:
    """构造与 vendor 原生 android.hardware.consumerir.xml 同风格的标准特性声明 XML。"""
    payload = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<permissions>\n'
        f'    <feature name="android.hardware.sensor.{sensor}" />\n'
        '</permissions>\n'
    ).encode('utf-8')
    root = ET.fromstring(payload)
    if root.tag != 'permissions' or len(root) != 1:
        raise ValueError(f'Invalid sensor XML structure for {sensor}')
    if root[0].tag != 'feature' or root[0].attrib != {'name': f'android.hardware.sensor.{sensor}'}:
        raise ValueError(f'Unexpected sensor feature entry for {sensor}')
    return payload


SENSOR_PERM_FILES = {
    f'etc/permissions/android.hardware.sensor.{name}.xml': _build_sensor_permission_xml(name)
    for name in SENSOR_FEATURES
}

ADDED_FILES = {
    path: (0o644, 0, VENDOR_CONFIGS_LABEL)
    for path in SENSOR_PERM_FILES
}

EXPECTED_ADDED_SHA256 = {
    path: sha256(content).hexdigest()
    for path, content in SENSOR_PERM_FILES.items()
}


def patch_vendor_prop_r44(content: bytes) -> bytes:
    """开启 r40 vendor build.prop 中两处 vendor.audio.dolby.ds2.enabled 开关，激活原厂杜比音效。"""
    digest = sha256(content).hexdigest()
    if digest != PROP_R40_SHA256:
        raise ValueError(f'vendor build.prop SHA-256 {digest} does not match r40 pin {PROP_R40_SHA256}')
    old = b'vendor.audio.dolby.ds2.enabled=false\n'
    new = b'vendor.audio.dolby.ds2.enabled=true\n'
    if content.count(old) != 2:
        raise ValueError(f'Expected exactly 2 occurrences of {old!r}, got {content.count(old)}')
    updated = content.replace(old, new)
    if updated.count(new) != 2:
        raise ValueError('Failed to update both vendor.audio.dolby.ds2.enabled entries')
    if updated.count(b'vendor.audio.dolby.ds2.hardbypass=false\n') != 2:
        raise ValueError('Unexpected vendor.audio.dolby.ds2.hardbypass state')
    if sha256(updated).hexdigest() != PROP_PATCHED_SHA256:
        raise ValueError('Patched vendor build.prop SHA-256 does not match r44 release pin')
    return updated


TRANSFORMS = {
    PROP_PATH: patch_vendor_prop_r44,
}

EXPECTED_MODIFIED_SHA256 = {
    PROP_PATH: PROP_PATCHED_SHA256,
}


def _add_vendor_tar_entry(
    archive: tarfile.TarFile,
    path: str,
    payload: bytes,
    mode: int = 0o644,
    gid: int = 0,
    label: str = VENDOR_CONFIGS_LABEL,
) -> None:
    """以 PAX 格式向 vendor.tar 追加带精确 SELinux 上下文与时间戳的新增文件。"""
    info = tarfile.TarInfo(name=f'./{path}')
    info.type = tarfile.REGTYPE
    info.mode = mode
    info.uid = 0
    info.gid = gid
    info.uname = 'root'
    info.gname = 'root'
    info.mtime = 32
    info.size = len(payload)
    info.pax_headers = {'SCHILY.xattr.security.selinux': label}
    archive.addfile(info, BytesIO(payload))


def stage_vendor(baseline_tar: Path, destination: Path) -> None:
    """基于 r40 vendor.tar 启用杜比总开关并追加 8 份标准传感器硬件特征声明 XML。"""
    with TemporaryDirectory(dir=destination.parent) as tmp:
        staged = Path(tmp) / 'vendor.tar'
        replace_tar_entries(baseline_tar, staged, TRANSFORMS)
        with tarfile.open(staged, 'r') as check_arc:
            existing = {item.name.removeprefix('./') for item in check_arc}
            overlap = set(SENSOR_PERM_FILES) & existing
            if overlap:
                raise ValueError(f'vendor.tar already contains r44 sensor permissions: {sorted(overlap)}')
        with tarfile.open(staged, 'a', format=tarfile.PAX_FORMAT) as archive:
            for path in sorted(SENSOR_PERM_FILES):
                fmode, fgid, flabel = ADDED_FILES[path]
                _add_vendor_tar_entry(archive, path, SENSOR_PERM_FILES[path], fmode, fgid, flabel)
        staged.replace(destination)
