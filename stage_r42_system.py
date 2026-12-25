"""r42 system 分区修复：校准单圆孔参数、禁用不稳定 LHDC 软编、关闭锁屏液态玻璃模式。"""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from prepare_dsu_r18 import replace_tar_entries
from stage_r40_system import LOCAL_PROP_PATH, SYSTEM_LABEL
from stage_r41_system import LOCAL_PROP_PATCHED_SHA256 as R41_LOCAL_PROP_SHA256

_TRANSPARENT_KEY = b'ro.config.sysui.keyguard_support_transparent_mode'


def patch_local_prop_r42(content: bytes) -> bytes:
    """在 r41 product_h/etc/prop/local.prop 基础上校准挖孔、禁用 LHDCv3/v5 并关闭锁屏透明模式。"""
    digest = sha256(content).hexdigest()
    if digest != R41_LOCAL_PROP_SHA256:
        raise ValueError(f'r41 {LOCAL_PROP_PATH} SHA-256 {digest} does not match {R41_LOCAL_PROP_SHA256}')

    updates = {
        # 红米 Note 12 Turbo 原厂居中单圆孔物理尺寸：宽 56px、高 94px、左偏移 512px、半径 28px
        b'msc.config.notch_size': (b'74,135,599,46', b'56,94,512,28'),
        # 禁用不稳定私有软编 LHDCv3(11)/LHDCv5(12)，保留内置 FDK-AAC(1)/LDAC(4)/aptX(2/3)/SBC(0)
        b'ro.config.bt_a2dp_disabled_enc': (b'6,9', b'6,9,11,12'),
    }
    seen = {k: 0 for k in updates}
    output = []
    for line in content.splitlines(keepends=True):
        body = line.rstrip(b'\r\n')
        ending = line[len(body):]
        key, sep, value = body.partition(b'=')
        key_stripped = key.strip()
        if sep and key_stripped == _TRANSPARENT_KEY:
            raise ValueError(f'Unexpected pre-existing {_TRANSPARENT_KEY.decode()} in {LOCAL_PROP_PATH}')
        if sep and key_stripped in updates:
            old_val, new_val = updates[key_stripped]
            if value != old_val:
                raise ValueError(f'Unexpected value for {key_stripped.decode()}: {value.decode()}')
            seen[key_stripped] += 1
            output.append(key_stripped + b'=' + new_val + ending)
            if key_stripped == b'msc.config.notch_size':
                # 关闭锁屏 KeyguardBlurUtils/TransparentModeStateManager 液态玻璃模式，不影响桌面和控制中心
                output.append(_TRANSPARENT_KEY + b'=0' + ending)
        else:
            output.append(line)

    if any(count != 1 for count in seen.values()):
        raise ValueError(f'Expected 1 occurrence of each r42 property, got {seen}')
    return b''.join(output)


TRANSFORMS = {
    LOCAL_PROP_PATH: patch_local_prop_r42,
}


def stage_system(source_tar: Path, destination_tar: Path) -> None:
    """基于 r41 system TAR 生成 r42 system TAR（仅修改 product_h/etc/prop/local.prop）。"""
    with TemporaryDirectory(dir=destination_tar.parent) as tmp:
        scratch = Path(tmp) / 'system.tar'
        replace_tar_entries(source_tar, scratch, TRANSFORMS)
        scratch.replace(destination_tar)


LOCAL_PROP_PATCHED_SHA256 = 'f52981b9f1cbaf0b90f58b77ef87ac4cd73701428fb0826bb51405499c26b108'

EXPECTED_MODIFIED_SHA256 = {
    LOCAL_PROP_PATH: LOCAL_PROP_PATCHED_SHA256,
}
