"""为 r45 vendor 分区恢复通过 /dev/lirc0 发送物理红外信号的能力。"""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from prepare_dsu_r18 import replace_tar_entries

WORK = Path(__file__).resolve().parent / 'work/dsu/r45'

IR_BIN_PATH = 'bin/hw/android.hardware.ir@1.0-service'
IR_BIN_SOURCE = WORK / 'ir/android.hardware.ir@1.0-service'
IR_BIN_R44_SHA256 = '421ae0f9dbbf4cefd046cd881c24cb64bbec705eb6f0207c41df61eefb6163a2'
IR_BIN_R45_SHA256 = '4ee668d447b1f97158c1578b6955b7038a078a0215fbd347c5dbc40ba6919f69'

VENDOR_FC_PATH = 'etc/selinux/vendor_file_contexts'
VENDOR_FC_R44_SHA256 = '50487682970bd18cfde0cf237f1372e75cc97a7ddcd8bbc908b73f0254fd7adc'
VENDOR_FC_R45_SHA256 = 'a82ea705985012875c26720c80d8ae2295f86c650d973c2ab3bbfc4dc3b6a1e3'

UEVENTD_RC_PATH = 'etc/ueventd.rc'
UEVENTD_RC_R44_SHA256 = '62476865da5b81f9c252fdc14441811c71e95d69b8acfbcaca5d13d866ea2c83'
UEVENTD_RC_R45_SHA256 = 'f73e00a2d912da1faf0817e961538ed06721d1d1d5615e98664fcfb48538f545'

INIT_TARGET_RC_PATH = 'etc/init/hw/init.target.rc'
INIT_TARGET_RC_R44_SHA256 = '83ea6ea157fb7fc05067a80cae7823670d2a18a2f51a96d00b0d9df723169ea8'
INIT_TARGET_RC_R45_SHA256 = '6a72b611804e4adc63bd2b22f171e9535824d28bfe5ddd22d994ef3cea5633ce'


def _check_sha256(content: bytes, expected: str, path: str, release: str) -> None:
    digest = sha256(content).hexdigest()
    if digest != expected:
        raise ValueError(f'{path}: SHA-256 {digest} does not match {release} pin {expected}')


def _check_config_baseline(content: bytes, expected: str, path: str) -> None:
    _check_sha256(content, expected, path, 'r44')
    if b'/dev/lirc0' in content:
        raise ValueError(f'{path}: already contains /dev/lirc0')


def _insert_after_anchor(content: bytes, anchor: bytes, addition: bytes, path: str) -> bytes:
    count = content.count(anchor)
    if count != 1:
        raise ValueError(f'{path}: expected exactly one anchor, found {count}')
    return content.replace(anchor, anchor + addition, 1)


def patch_ir_service_r45(content: bytes) -> bytes:
    """将 r44 红外服务替换为支持 /dev/lirc0 的已校验 ELF。"""
    _check_sha256(content, IR_BIN_R44_SHA256, IR_BIN_PATH, 'r44')
    payload = IR_BIN_SOURCE.read_bytes()
    if len(payload) != 66808:
        raise ValueError(f'{IR_BIN_SOURCE}: expected 66808 bytes, got {len(payload)}')
    if not payload.startswith(b'\x7fELF'):
        raise ValueError(f'{IR_BIN_SOURCE}: invalid ELF magic')
    _check_sha256(payload, IR_BIN_R45_SHA256, IR_BIN_PATH, 'r45')
    return payload


def patch_vendor_file_contexts_r45(content: bytes) -> bytes:
    """为 /dev/lirc0 设置与 /dev/ir_spi 一致的 SELinux 标签。"""
    _check_config_baseline(content, VENDOR_FC_R44_SHA256, VENDOR_FC_PATH)
    anchor = b'/dev/ir_spi                                      u:object_r:ir_spi_device:s0\n'
    addition = b'/dev/lirc0                                       u:object_r:ir_spi_device:s0\n'
    updated = _insert_after_anchor(content, anchor, addition, VENDOR_FC_PATH)
    _check_sha256(updated, VENDOR_FC_R45_SHA256, VENDOR_FC_PATH, 'r45')
    return updated


def patch_ueventd_rc_r45(content: bytes) -> bytes:
    """在 ueventd 配置末尾声明 /dev/lirc0 的访问权限。"""
    _check_config_baseline(content, UEVENTD_RC_R44_SHA256, UEVENTD_RC_PATH)
    if not content.endswith(b'\n'):
        raise ValueError(f'{UEVENTD_RC_PATH}: missing final newline')
    updated = content + (
        b'\n# Marble physical IR transmitter (/dev/lirc0)\n'
        b'/dev/lirc0                                               0660    system  system\n'
    )
    _check_sha256(updated, UEVENTD_RC_R45_SHA256, UEVENTD_RC_PATH, 'r45')
    return updated


def patch_init_target_rc_r45(content: bytes) -> bytes:
    """在设置 /dev/ir_spi 权限的同一段启动配置中设置 /dev/lirc0 权限。"""
    _check_config_baseline(content, INIT_TARGET_RC_R44_SHA256, INIT_TARGET_RC_PATH)
    anchor = b'    chmod 0660 /dev/ir_spi\n    chown system system /dev/ir_spi\n'
    addition = b'    chmod 0660 /dev/lirc0\n    chown system system /dev/lirc0\n'
    updated = _insert_after_anchor(content, anchor, addition, INIT_TARGET_RC_PATH)
    _check_sha256(updated, INIT_TARGET_RC_R45_SHA256, INIT_TARGET_RC_PATH, 'r45')
    return updated


TRANSFORMS = {
    IR_BIN_PATH: patch_ir_service_r45,
    VENDOR_FC_PATH: patch_vendor_file_contexts_r45,
    UEVENTD_RC_PATH: patch_ueventd_rc_r45,
    INIT_TARGET_RC_PATH: patch_init_target_rc_r45,
}

EXPECTED_MODIFIED_SHA256 = {
    IR_BIN_PATH: IR_BIN_R45_SHA256,
    VENDOR_FC_PATH: VENDOR_FC_R45_SHA256,
    UEVENTD_RC_PATH: UEVENTD_RC_R45_SHA256,
    INIT_TARGET_RC_PATH: INIT_TARGET_RC_R45_SHA256,
}


def stage_vendor(baseline_tar: Path, destination: Path) -> None:
    """替换归档中的四个条目，保留元数据，并在校验通过后原子发布。"""
    with TemporaryDirectory(dir=destination.parent) as tmp:
        staged = Path(tmp) / 'vendor.tar'
        replace_tar_entries(baseline_tar, staged, TRANSFORMS)
        staged.replace(destination)
