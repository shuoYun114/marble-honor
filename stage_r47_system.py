"""r47 system 离线补丁，以已打包的 r46-compat 为输入。"""

from hashlib import sha1
from pathlib import Path
from struct import pack_into
import subprocess
from tempfile import TemporaryDirectory
from zlib import adler32

from prepare_dsu_r18 import replace_tar_entries
from r46_avatar import PATH, TARGET as SOURCE
from r46_jar import replace_stored_dex
from stage_r45_system import _check_source


TARGET = '4b3f204e19c45a8cbeddd8ec3e5f4d71c1fde089d2bf3cdc4825fc59fed1738d'
OFFSET = 0x251A0C
OLD = bytes.fromhex(
    '1203 1a00 7129 2201 0624 1b02 aa52 0100 7020 e8e8 2100 1202 '
    '7130 913d 3102 0c01 6e10 84ea 0100 0c01 6e20 22ea 1000 0a03'
)


def _battery_dex(content):
    # BatteryService.isWirelessCharge()：v3 是 this，原方法在 0x18 返回 v3。
    if not content.startswith(OLD + b'\x0f\x03', OFFSET):
        raise ValueError('未找到预期的 BatteryService 无线充电判断')
    dex = bytearray(content)
    dex[OFFSET:OFFSET + len(OLD)] = bytes.fromhex(
        '0731 1203 '        # 保存 this，缺少健康快照时默认 false
        '5411 a63b '        # v1 = this.mHealthInfo
        '3801 1400 '        # if-eqz v1, 0x18
        '5513 7809 '        # v3 = v1.chargerWirelessOnline
    ).ljust(len(OLD), b'\0')
    dex[12:32] = sha1(dex[32:]).digest()
    pack_into('<I', dex, 8, adler32(dex[12:]))
    return bytes(dex)


def patch_battery(content):
    _check_source(content, SOURCE, PATH)
    result = replace_stored_dex(content, 'classes.dex', _battery_dex)
    _check_source(result, TARGET, PATH)
    return result


VIP_PATH = 'system/lib64/libiAwareVipSched.so'
VIP_SOURCE = 'c17e4ce32a0fdf2f9a371da2c0903d55c11cef310d2888c5e2ec2431dc46f2c5'
VIP_TARGET = '182840b561ff59bc7d0f21073617082004f9d440e6709597fef3514c98d71600'
VIP_ASM = Path(__file__).parent / 'vip-r47/get_instance.S'
VIP_ASM_SHA256 = '9bddf3b34172fe2266ca94edf82f223d0d65c7513126113336a0c1c4e3ab8d45'


def patch_vip(content):
    """给缺失的 /proc/vip/ioctl 加有限退避；保留原锁、日志和有效 ioctl。"""
    _check_source(content, VIP_SOURCE, VIP_PATH)
    source = VIP_ASM.read_bytes()
    _check_source(source, VIP_ASM_SHA256, str(VIP_ASM))
    with TemporaryDirectory() as tmp:
        obj, raw = Path(tmp) / 'vip.o', Path(tmp) / 'vip.bin'
        subprocess.run(['aarch64-linux-gnu-as', '-o', obj, '-'], input=source, check=True)
        subprocess.run(['aarch64-linux-gnu-objcopy', '-O', 'binary', '-j', '.text', obj, raw], check=True)
        code = raw.read_bytes()
    # 该版 ELF 的 .text 文件偏移与虚拟地址一致，两个片段之间的成功日志不动。
    result = bytearray(content)
    for start, end in ((0x40cc, 0x4104), (0x4128, 0x4150)):
        result[start:end] = code[start:end]
    _check_source(result, VIP_TARGET, VIP_PATH)
    return bytes(result)


TRANSFORMS = {PATH: patch_battery, VIP_PATH: patch_vip}
EXPECTED_MODIFIED_SHA256 = {PATH: TARGET, VIP_PATH: VIP_TARGET}
RELEASES = ('r47', 'r47-touch', 'r47-sim', 'r47-window')


def system_plan(release='r47'):
    if release == 'r47':
        return TRANSFORMS, EXPECTED_MODIFIED_SHA256
    if release not in RELEASES:
        raise ValueError(f'未知 r47 候选：{release}')
    import r47_doubletap as touch
    transforms = {**TRANSFORMS, touch.PATH: touch.patch}
    pins = {**EXPECTED_MODIFIED_SHA256, touch.PATH: touch.TARGET}
    if release in ('r47-sim', 'r47-window'):
        import r47_sim as sim
        transforms.update(sim.TRANSFORMS)
        pins.update(sim.TARGETS)
    if release == 'r47-window':
        import r47_avatar as avatar
        transforms[PATH] = avatar.patch
        pins[PATH] = avatar.TARGET
    return transforms, pins


def stage_system(source: Path, destination: Path, *, release='r47'):
    if source.resolve() == destination.resolve():
        raise ValueError('不得覆写 r46-compat 基线')
    replace_tar_entries(source, destination, system_plan(release)[0])
