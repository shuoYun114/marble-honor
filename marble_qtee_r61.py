"""r61 system_ext QTEE 防 ANR 补丁：消除缺失荣耀 QTEE/TA 时的 52.5 秒同步睡眠阻塞。

真机 last_anr.txt 现场证据：
- com.hihonor.securityserver 主线程每 30-40 秒调用 HwKeystoreService::Init ->
  KmOpen -> TeecOpen -> OpenKmSession -> TEEC_OpenSession ->
  QTEEGPConnectorClient::doLoadHidl -> recoverHidl -> sleep(1)。
- libQTEEConnector_system.so 的 4 个 recoverAidl/recoverHidl 在服务缺失时各自循环
  10 次 sleep(1)（10 秒），libhwkeymaster_ca_qtee.so 的 OpenKmSession 外层又展开
  5 次 TEEC_OpenSession + 5 次 usleep(500000)（合计最长阻塞 52.5 秒），持续触发
  system_app_anr 并伴随 1.88 秒系统卡顿。

修复策略（仅修改原生 .so，不触碰任何平台签名 APK）：
1. libhwkeymaster_ca_qtee.so：保留第 1 次 TEEC_OpenSession 探测与错误日志；失败后将真实
   错误码保存到 w19，直接跳往原生清理释放路径 0xf2b8 返回错误码，消除 4 次重复重试与
   5 次 usleep(500000)。
2. libQTEEConnector_system.so：4 个 recoverAidl/recoverHidl 均保留第 1 次真实探测与原生
   内存/对象清理，失败后不再 sleep(1) 重试 9 次，立即安全返回 false。
"""
from pathlib import Path
import struct

from stage_r45_system import _check_source

KEYMASTER_PATH = 'lib64/libhwkeymaster_ca_qtee.so'
KEYMASTER_SOURCE = 'b906169f48125f2957c9f7635c2bbee013971e999e35771dd4116627aa3997cb'
KEYMASTER_TARGET = 'c1204007b3a7046be378f6717b5329fdb92c76129784e1ca9a90e2796ca3bf4c'
KEYMASTER_PATCHES = (
    # OpenKmSession: mov w3, w0 -> mov w19, w0（保存真实错误码供 0xf2b8 失败路径返回）
    (0xf144, 0x2a0003e3, 0x2a0003f3),
    # OpenKmSession: nop -> mov w3, w19（保留原生 __android_log_print 错误码参数）
    (0xf148, 0xd503201f, 0x2a1303e3),
    # OpenKmSession: mov w0, #0xa120 -> b 0xf2b8（跳过 usleep(500000) 与后续 4 轮重试）
    (0xf160, 0x52942400, 0x14000056),
)

CONNECTOR_PATH = 'lib64/libQTEEConnector_system.so'
CONNECTOR_SOURCE = 'e92efe615d167b968b0a6c6c27e4dc5217e91759a390419557d561fd81827726'
CONNECTOR_TARGET = '4190e96d795d066f01a35bf045a8963147452c0a93e7255130c6b376cfbf1d9d'
CONNECTOR_PATCHES = (
    # QTEEConnectorClient::recoverAidl: 移除 sleep(1) 与 10 次重试回跳，保留 std::string 释放
    (0x9280, 0x940023c8, 0xd503201f),
    (0x92b0, 0x35fff3fc, 0xd503201f),
    # QTEEConnectorClient::recoverHidl: 第 1 次失败后直接跳 0xa07c 返回 false，不再 sleep(1)
    (0x9f5c, 0x52800020, 0x14000048),
    # QTEEGPConnectorClient::recoverAidl: 移除 sleep(1) 与 10 次重试回跳，保留 std::string 释放
    (0xdab4, 0x940011bb, 0xd503201f),
    (0xdae4, 0x35fff3fc, 0xd503201f),
    # QTEEGPConnectorClient::recoverHidl: 第 1 次失败后直接跳 0xe788 返回 false，不再 sleep(1)
    (0xe634, 0x52800020, 0x14000055),
)

SPECS = {
    KEYMASTER_PATH: (KEYMASTER_SOURCE, KEYMASTER_TARGET, KEYMASTER_PATCHES),
    CONNECTOR_PATH: (CONNECTOR_SOURCE, CONNECTOR_TARGET, CONNECTOR_PATCHES),
}


def patch_elf(data: bytes, path: str) -> bytes:
    """校验输入摘要与每条原始指令，写入精准等长指令补丁并锁定输出摘要。"""
    source, target, patches = SPECS[path]
    _check_source(data, source, path)
    buf = bytearray(data)
    for offset, expected, replacement in patches:
        actual = struct.unpack_from('<I', buf, offset)[0]
        if actual != expected:
            raise ValueError(f'{path} @ {offset:#x} 指令不匹配: {actual:#x} != {expected:#x}')
        struct.pack_into('<I', buf, offset, replacement)
    result = bytes(buf)
    _check_source(result, target, path)
    return result


def apply(tree: Path) -> dict[str, str]:
    """对解包后的 system_ext 目录应用 QTEE 防 ANR 补丁。"""
    digests = {}
    for rel, (_, target, _) in SPECS.items():
        file_path = tree / rel
        file_path.write_bytes(patch_elf(file_path.read_bytes(), rel))
        digests[rel] = target
    return digests
