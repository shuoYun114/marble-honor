"""合并 r61 的冻结恢复、双卡 IMS、人脸会话、跨设备服务和双击唤醒补丁。"""
from hashlib import sha1
from pathlib import Path
from struct import pack_into
from zlib import adler32

import build_r59
import marble_face_session_r61 as session
import marble_freezer_commit as freezer
import marble_ims_mapping as mapping
import marble_radio_death as phone
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source
from stage_r50_system import read

ROOT = Path(__file__).resolve().parent
R58_SYSTEM = ROOT / 'linux-dsu/r58-background-trial/system.img'

SERVICES = 'system/framework/services.jar'
SERVICES_TREE = SERVICES + '.fsv_meta'
R58_SERVICES_SOURCE = freezer.SOURCE
R59_SERVICES_SOURCE = '097f8b073b2456066a509c7a843237d8a07147115a03684e7afb803faa64f241'
R59_SERVICES_TREE_SOURCE = 'f9b2b9c79bd372d89dc7e5bec651f80fe9553fbf06f9f532d2922b998b3826d8'
PREVIOUS_SERVICES_TARGET = '89c4eb5c3719feedc24eb5080f25782c357ff3ac293bb410462b21915a6791b5'
PREVIOUS_SERVICES_TREE_TARGET = 'ad0585db089b35a8770031ade254813547df7e9af97054c48d4bbb07ad03323b'

SERVICES_TARGET = '5e0d8a15084323d6b6e6a42ce8d8c15b3744f78d8cfac0d46e549edcb0c9bb44'
SERVICES_TREE_TARGET = 'd3e4a0500257bf6d056d6223599d968f6d805386fc46ee8383531603bd4ac46e'
ANALYSIS = ROOT / '.r63-analysis'

TELEPHONY = mapping.PATH
TELEPHONY_TREE = mapping.TREE
R58_TELEPHONY_SOURCE = 'd5461d733518ee177f4bd8aab6cbbf69a6b10725469fc37258501c823c48daf2'
R58_TELEPHONY_TREE_SOURCE = '68c895b98b9c19a2794c232ea6a1c1b6207d2b972918ef4d22d4dad9772decbf'
TELEPHONY_TARGET = mapping.TARGET
TELEPHONY_TREE_TARGET = mapping.TREE_TARGET

FACE_OFFSET = 0x6357de
FACE_OLD = bytes.fromhex('54104e421a07f8c56e20490970000a00')
FACE_NEW = bytes.fromhex('6200c8067110894200000c0021000000')


def _patch_classes_dex(dex: bytes) -> bytes:
    """在已合入冻结异常恢复的 services/classes.dex 上应用 FaceService 启动条件补丁。"""
    _check_source(dex, freezer.DEX_TARGET, 'radio-touch-ims services/classes.dex')
    end = FACE_OFFSET + len(FACE_OLD)
    if dex[FACE_OFFSET:end] != FACE_OLD:
        raise ValueError('services/classes.dex FaceService 补丁位点字节不符')
    result = bytearray(dex)
    result[FACE_OFFSET:end] = FACE_NEW
    result[12:32] = sha1(result[32:]).digest()
    pack_into('<I', result, 8, adler32(result[12:]))
    return bytes(result)


def _enable_double_tap(dex: bytes) -> bytes:
    """本机有双击手势。只声明支持，是否开启仍由当前用户的安全设置决定。"""
    # readConfigurationLocked 的 00c8 读取 config_supportDoubleTapWake 的结果。
    # 保留取资源的调用和下一条 iput-boolean，只把 move-result v0 换成 const/4 v0, 1。
    pc = 0x26ea64
    if dex[pc - 12:pc + 6] != bytes.fromhex('1401 a502 1101 6e20 c509 1000 0a00 5c30 e622'):
        raise ValueError('电源服务双击能力指令不符')
    result = bytearray(dex)
    result[pc:pc + 2] = b'\x12\x10'
    result[12:32] = sha1(result[32:]).digest()
    pack_into('<I', result, 8, adler32(result[12:]))
    return bytes(result)


def merge_services(rti_services: bytes) -> bytes:
    """保留人脸和跨设备服务改动，在电源服务中声明双击能力。"""
    _check_source(rti_services, freezer.TARGET, 'radio-touch-ims services.jar')
    merged = replace_stored_dex(rti_services, 'classes.dex', _patch_classes_dex)
    merged = replace_stored_dex(merged, 'classes4.dex',
                                lambda dex: build_r59.patch_services(dex, 'classes4.dex'))
    _check_source(merged, PREVIOUS_SERVICES_TARGET, '上一版 r61 services.jar')
    merged = replace_stored_dex(merged, 'classes.dex', session.rewrite)
    merged = replace_stored_dex(merged, 'classes3.dex', _enable_double_tap)
    _check_source(merged, SERVICES_TARGET, SERVICES)
    return merged


def build_services_from_r58(r58_services: bytes) -> tuple[bytes, bytes]:
    """从 r58 原件生成包含电源服务改动的完整服务包及校验树。"""
    _check_source(r58_services, R58_SERVICES_SOURCE, 'r58 services.jar')
    rti_services = freezer.patch(r58_services)
    merged = merge_services(rti_services)
    tree = metadata(merged)
    _check_source(tree, SERVICES_TREE_TARGET, SERVICES_TREE)
    return merged, tree


def build_telephony_from_r58(r58_tel: bytes, r58_tel_tree: bytes) -> tuple[bytes, bytes]:
    """从 r58 原件应用双卡无线电死亡监听与 IMS 换卡映射复核补丁，并生成校验树。"""
    _check_source(r58_tel, R58_TELEPHONY_SOURCE, 'r58 telephony-common.jar')
    _check_source(r58_tel_tree, R58_TELEPHONY_TREE_SOURCE, 'r58 telephony-common.jar.fsv_meta')
    if metadata(r58_tel) != r58_tel_tree:
        raise ValueError('r58 电话框架与校验树不一致')
    after_death = phone.patch(r58_tel)
    merged = mapping.patch(after_death)
    _check_source(merged, TELEPHONY_TARGET, TELEPHONY)
    tree = metadata(merged)
    _check_source(tree, TELEPHONY_TREE_TARGET, TELEPHONY_TREE)
    return merged, tree


def read_baseline(image: Path, rel: str) -> bytes:
    if image.is_file():
        return read(image, rel)
    revision = {'r58-background-trial': 'r58', 'r59-connect': 'r59'}[image.parent.name]
    name = revision + '_' + Path(rel).name
    if (ANALYSIS / name).is_file():
        return (ANALYSIS / name).read_bytes()
    return (ROOT / '.r62-analysis' / name).read_bytes()


def apply(tree: Path) -> None:
    """在 r59-connect/system.img 解包树上应用 r61 服务与电话框架合并补丁。"""
    # 校验当前解包树确为 r59-connect 基线
    _check_source((tree / SERVICES).read_bytes(), R59_SERVICES_SOURCE, SERVICES)
    _check_source((tree / SERVICES_TREE).read_bytes(), R59_SERVICES_TREE_SOURCE, SERVICES_TREE)
    _check_source((tree / TELEPHONY).read_bytes(), R58_TELEPHONY_SOURCE, TELEPHONY)
    _check_source((tree / TELEPHONY_TREE).read_bytes(), R58_TELEPHONY_TREE_SOURCE, TELEPHONY_TREE)

    # 从锁定的 r58 原件确定性生成合并产物，避免依赖中间预检文件
    r58_services = read_baseline(R58_SYSTEM, SERVICES)
    r58_tel = read_baseline(R58_SYSTEM, TELEPHONY)
    r58_tel_tree = read_baseline(R58_SYSTEM, TELEPHONY_TREE)

    new_services, new_services_tree = build_services_from_r58(r58_services)
    new_tel, new_tel_tree = build_telephony_from_r58(r58_tel, r58_tel_tree)

    (tree / SERVICES).write_bytes(new_services)
    (tree / SERVICES_TREE).write_bytes(new_services_tree)
    (tree / TELEPHONY).write_bytes(new_tel)
    (tree / TELEPHONY_TREE).write_bytes(new_tel_tree)
