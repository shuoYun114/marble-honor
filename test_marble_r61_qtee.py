"""r61 system_ext QTEE 防 ANR 补丁单元测试（基于真实 r59-connect/system_ext.img）。"""
from hashlib import sha256
from pathlib import Path
import struct
import subprocess
import tempfile
from unittest import TestCase

import marble_qtee_r61 as qtee
from stage_r50_system import read

ROOT = Path(__file__).resolve().parent
BASE = ROOT / 'linux-dsu/r59-connect/system_ext.img'


class QteeR61Tests(TestCase):
    def test_keymaster_patch_eliminates_retry_sleep_and_preserves_cleanup(self):
        orig = read(BASE, qtee.KEYMASTER_PATH)
        self.assertEqual(sha256(orig).hexdigest(), qtee.KEYMASTER_SOURCE)
        # 修前必现：0xf160 加载 usleep(500000) 参数并调用 usleep，且未将错误码保存至 w19
        self.assertEqual(struct.unpack_from('<I', orig, 0xf144)[0], 0x2a0003e3)
        self.assertEqual(struct.unpack_from('<I', orig, 0xf160)[0], 0x52942400)

        patched = qtee.patch_elf(orig, qtee.KEYMASTER_PATH)
        self.assertEqual(len(patched), len(orig))
        self.assertEqual(sha256(patched).hexdigest(), qtee.KEYMASTER_TARGET)
        # 幂等保护：禁止重复打补丁
        with self.assertRaises(ValueError):
            qtee.patch_elf(patched, qtee.KEYMASTER_PATH)

        # 反汇编核验：保留首次 TEEC_OpenSession + 错误码入 w19/w3 + 跳转原生释放路径 0xf2b8
        with tempfile.NamedTemporaryFile(suffix='.so') as f:
            f.write(patched)
            f.flush()
            asm = subprocess.check_output(
                ['llvm-objdump', '-d', '--start-address=0xf138', '--stop-address=0xf168', f.name],
                text=True,
            )
            self.assertIn('bl\t0x12bb0 <TEEC_OpenSession@plt>', asm)
            self.assertIn('cbz\tw0, 0xf2b4 <OpenKmSession+0x43c>', asm)
            self.assertIn('mov\tw19, w0', asm)
            self.assertIn('mov\tw3, w19', asm)
            self.assertIn('b\t0xf2b8 <OpenKmSession+0x440>', asm)

    def test_connector_patch_eliminates_all_four_recover_sleeps(self):
        orig = read(BASE, qtee.CONNECTOR_PATH)
        self.assertEqual(sha256(orig).hexdigest(), qtee.CONNECTOR_SOURCE)
        patched = qtee.patch_elf(orig, qtee.CONNECTOR_PATH)
        self.assertEqual(len(patched), len(orig))
        self.assertEqual(sha256(patched).hexdigest(), qtee.CONNECTOR_TARGET)
        with self.assertRaises(ValueError):
            qtee.patch_elf(patched, qtee.CONNECTOR_PATH)

        with tempfile.NamedTemporaryFile(suffix='.so') as f:
            f.write(patched)
            f.flush()
            asm_aidl1 = subprocess.check_output(
                ['llvm-objdump', '-d', '--start-address=0x927c', '--stop-address=0x92b8', f.name], text=True)
            self.assertNotIn('<sleep@plt>', asm_aidl1)
            self.assertNotIn('cbnz\tw28', asm_aidl1)
            self.assertIn('_ZdlPvm@plt', asm_aidl1)
            self.assertIn('b\t0x92d0', asm_aidl1)

            asm_hidl1 = subprocess.check_output(
                ['llvm-objdump', '-d', '--start-address=0x9f58', '--stop-address=0x9f64', f.name], text=True)
            self.assertIn('b\t0xa07c', asm_hidl1)

            asm_aidl2 = subprocess.check_output(
                ['llvm-objdump', '-d', '--start-address=0xdab0', '--stop-address=0xdaec', f.name], text=True)
            self.assertNotIn('<sleep@plt>', asm_aidl2)
            self.assertNotIn('cbnz\tw28', asm_aidl2)
            self.assertIn('_ZdlPvm@plt', asm_aidl2)
            self.assertIn('b\t0xdb04', asm_aidl2)

            asm_hidl2 = subprocess.check_output(
                ['llvm-objdump', '-d', '--start-address=0xe630', '--stop-address=0xe63c', f.name], text=True)
            self.assertIn('b\t0xe788', asm_hidl2)

    def test_apply_writes_both_libraries_in_tree(self):
        with tempfile.TemporaryDirectory() as td:
            tree = Path(td)
            for rel in qtee.SPECS:
                p = tree / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(read(BASE, rel))
            digests = qtee.apply(tree)
            self.assertEqual(digests, {
                qtee.KEYMASTER_PATH: qtee.KEYMASTER_TARGET,
                qtee.CONNECTOR_PATH: qtee.CONNECTOR_TARGET,
            })
            for rel, digest in digests.items():
                self.assertEqual(sha256((tree / rel).read_bytes()).hexdigest(), digest)
