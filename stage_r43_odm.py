"""r43 ODM 分区修复：清理 ColorOS 报错权限 XML 并禁用 5 个残留 oplus 充电/性能/NFC 空跑服务。"""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from prepare_dsu_r18 import replace_tar_entries

OPLUS_NFC_GRANT_PATH = 'etc/permissions/sku_marble/oplus_nfc_default_grant_permissions_list.xml'
OPLUS_CHARGER_RC_PATH = 'etc/init/vendor.oplus.hardware.charger-V6-service.rc'
OPLUS_PERF_RC_PATH = 'etc/init/vendor-oplus-hardware-performance-V1-service.rc'
OPLUS_POWERMON_RC_PATH = 'etc/init/vendor-oplus-hardware-power-powermonitor-V1-service.rc'
OPLUS_NFC_AIDL_RC_PATH = 'etc/init/vendor.oplus.hardware.nfc_aidl-service.rc'
OPLUS_NFC_EXTNS_RC_PATH = 'etc/init/vendor.oplus.hardware.nfcExtns-service.rc'

BASELINE_SHA256 = {
    OPLUS_NFC_GRANT_PATH: '55d8cc157732bf5453f8663e5f0ff395baa0089d26b69f4db5a0d3f46337b7ca',
    OPLUS_CHARGER_RC_PATH: 'b65cc2f11f8f8a9c32bc558a02c30cfea70acf3ab4637f3135c08c88aec095bb',
    OPLUS_PERF_RC_PATH: '0caffb8f23e8bf1f075bbb37438950d67fc0e272220f8dd7f9b555c32c15ab95',
    OPLUS_POWERMON_RC_PATH: 'de194926863d3b0f6f9e77ba7ac7ca003b02137856d14042d66e4cee98580fcd',
    OPLUS_NFC_AIDL_RC_PATH: '8721993cfd215a31091191a707729098f6ff90e1c56bbcabbac0720af2296765',
    OPLUS_NFC_EXTNS_RC_PATH: 'bbec9cc3d02be08793e869bbc456bce63bb55746bbeaa29a23f163249e4aab05',
}

_EMPTY_PERMISSIONS_XML = (
    b'<?xml version="1.0" encoding="utf-8"?>\n'
    b'<!-- Disabled legacy OPLUS default-grant list placed under /odm/etc/permissions -->\n'
    b'<permissions />\n'
)


def _verify_baseline(path: str, content: bytes) -> None:
    expected = BASELINE_SHA256[path]
    digest = sha256(content).hexdigest()
    if digest != expected:
        raise ValueError(f'r40 odm {path} SHA-256 {digest} does not match {expected}')


def patch_oplus_nfc_grant_xml(content: bytes) -> bytes:
    """将误放在 /odm/etc/permissions 下的 <packages> 文件替换为空合法 <permissions /> 消除开机解析异常。"""
    _verify_baseline(OPLUS_NFC_GRANT_PATH, content)
    root = ET.fromstring(content)
    if root.tag != 'packages':
        raise ValueError(f'Expected legacy <packages> root in {OPLUS_NFC_GRANT_PATH}, got {root.tag}')
    verified = ET.fromstring(_EMPTY_PERMISSIONS_XML)
    if verified.tag != 'permissions' or len(verified) != 0:
        raise ValueError('Generated empty permissions XML is invalid')
    return _EMPTY_PERMISSIONS_XML


def _disable_rc_service(path: str, service_name: str, content: bytes, disable_triggers: bool = False) -> bytes:
    """为指定 ColorOS 残留 init rc 服务追加 disabled；按需注释冲突的 on 触发块。"""
    _verify_baseline(path, content)
    lines = content.splitlines(keepends=True)
    header_prefix = f'service {service_name} '.encode('ascii')
    matches = [i for i, line in enumerate(lines) if line.startswith(header_prefix)]
    if len(matches) != 1:
        raise ValueError(f'Expected exactly one {service_name} service block in {path}')

    svc_idx = matches[0]
    ending = b'\r\n' if lines[svc_idx].endswith(b'\r\n') else b'\n'
    # 找到 service 块末尾（下一个非缩进非空非注释行或文件尾）
    end_idx = svc_idx + 1
    while end_idx < len(lines):
        stripped = lines[end_idx].strip()
        if stripped and not lines[end_idx].startswith((b' ', b'\t')) and not stripped.startswith(b'#'):
            break
        if stripped == b'disabled':
            raise ValueError(f'Service {service_name} in {path} is already disabled')
        end_idx += 1

    # 将 disabled 插入到 service 块最后一个有效配置行之后
    insert_at = end_idx
    while insert_at > svc_idx + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    lines.insert(insert_at, b'    disabled' + ending)

    if disable_triggers:
        # 注释所有 on ... 触发块，防止 ColorOS 残留充电脚本改写电池与快充 sysfs 权限
        in_trigger = False
        patched_lines = []
        for line in lines:
            stripped = line.strip()
            if not line.startswith((b' ', b'\t')) and stripped.startswith(b'on '):
                in_trigger = True
                patched_lines.append(b'# ' + line)
            elif in_trigger:
                if stripped and not line.startswith((b' ', b'\t')) and not stripped.startswith(b'#'):
                    in_trigger = False
                    patched_lines.append(line)
                elif stripped and not stripped.startswith(b'#'):
                    patched_lines.append(b'# ' + line)
                else:
                    patched_lines.append(line)
            else:
                patched_lines.append(line)
        lines = patched_lines

    return b''.join(lines)


def patch_oplus_charger_rc(content: bytes) -> bytes:
    return _disable_rc_service(OPLUS_CHARGER_RC_PATH, 'oplus_charger_hal_service', content, disable_triggers=True)


def patch_oplus_perf_rc(content: bytes) -> bytes:
    return _disable_rc_service(OPLUS_PERF_RC_PATH, 'oplus.performance.hal.service-1-0', content)


def patch_oplus_powermon_rc(content: bytes) -> bytes:
    return _disable_rc_service(OPLUS_POWERMON_RC_PATH, 'oplus.powermonitor.hal.service-1-0', content)


def patch_oplus_nfc_aidl_rc(content: bytes) -> bytes:
    return _disable_rc_service(OPLUS_NFC_AIDL_RC_PATH, 'oplusnfc_aidl_hal_service', content)


def patch_oplus_nfc_extns_rc(content: bytes) -> bytes:
    return _disable_rc_service(OPLUS_NFC_EXTNS_RC_PATH, 'nfcExtnsService', content)


TRANSFORMS = {
    OPLUS_NFC_GRANT_PATH: patch_oplus_nfc_grant_xml,
    OPLUS_CHARGER_RC_PATH: patch_oplus_charger_rc,
    OPLUS_PERF_RC_PATH: patch_oplus_perf_rc,
    OPLUS_POWERMON_RC_PATH: patch_oplus_powermon_rc,
    OPLUS_NFC_AIDL_RC_PATH: patch_oplus_nfc_aidl_rc,
    OPLUS_NFC_EXTNS_RC_PATH: patch_oplus_nfc_extns_rc,
}


def stage_odm(source_tar: Path, destination_tar: Path) -> None:
    """基于 r40 odm TAR 生成 r43 odm TAR（仅修改上述 6 个残留文件，保留所有原权限与 SELinux 标签）。"""
    with TemporaryDirectory(dir=destination_tar.parent) as tmp:
        scratch = Path(tmp) / 'odm.tar'
        replace_tar_entries(source_tar, scratch, TRANSFORMS)
        scratch.replace(destination_tar)


EXPECTED_MODIFIED_SHA256 = {
    OPLUS_NFC_GRANT_PATH: '0a6973aa73a0573d010cd1963ce3c4b2dfabf413a10ff02bbcd2bd6b4bfa81ec',
    OPLUS_CHARGER_RC_PATH: '22870301efc0facd0617693ef9b2a46ddc5a7ae2185935247bc0618bacfd1c82',
    OPLUS_PERF_RC_PATH: 'ebf007d996f3afd47ba501bde2f435f96f9041a0702cb14af32b50d60ff35abe',
    OPLUS_POWERMON_RC_PATH: 'c9ee1da44f56b4bed3592c123640dad7297be30ef922a3af98decc47d42025bd',
    OPLUS_NFC_AIDL_RC_PATH: 'f2ef2038ee8c77f2e9f05adbeed891dc6193b7f208320a7046104eccc1d111c6',
    OPLUS_NFC_EXTNS_RC_PATH: 'e0dd107d3669c28f01e73016584a31e12f4a94e5a67cba3e5277df8e6c5a5e53',
}
