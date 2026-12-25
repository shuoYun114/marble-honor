"""对照真实库中 GetInstance 持锁段，验证缺失节点的退避和重新探测。"""

from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from prepare_dsu_r18 import WORK
from stage_r47_system import TRANSFORMS


IMAGE = WORK / 'r46-compat-trial/system.img'
VIP = 'system/lib64/libiAwareVipSched.so'
OBJDUMP = 'aarch64-linux-gnu-objdump'


def probe(code, fd, error):
    # 仅模拟持锁区从空实例至打开成功或失败日志的路径。保留 fd 供下一轮探测。
    pc, calls, w0, w8, w19, diff = 0x40cc, 0, None, None, None, None
    for _ in range(45):
        if pc in (0x4104, 0x4150, 0x4180):
            return fd, calls, pc
        op = code[pc]
        pc += 4
        if op.startswith('ldr w8, [x2'):
            w8 = fd
        elif op == 'cmn w8, #0x1':
            diff = w8 + 1
        elif op == 'cmp w19, #0x2':
            diff = w19 - 2
        elif op.startswith(('b.lt ', 'b.gt ', 'b.ne ')):
            branch, target = op.split()
            if {'b.lt': diff < 0, 'b.gt': diff > 0, 'b.ne': diff != 0}[branch]:
                pc = int(target, 16)
        elif op.startswith('b '):
            pc = int(op.split()[1], 16)
        elif op.startswith('bl 4800'):
            calls += 1
            w0 = -1 if error else 17
        elif op.startswith('str w0, [x2'):
            fd = w0
        elif op.startswith('tbnz w0, #31, '):
            if w0 < 0:
                pc = int(op.split()[-1], 16)
        elif op.startswith('tbz w8, #31, '):
            if w8 >= 0:
                pc = int(op.split()[-1], 16)
        elif op == 'ldr w19, [x0]':
            w19 = error
        elif op.startswith('mov w8, #'):
            w8 = int(op.split('#')[1], 0)
            if w8 >= 2**31:
                w8 -= 2**32
        elif op == 'add w8, w8, #0x1':
            w8 += 1
        elif op == 'str w8, [x20]':
            fd = w8
        elif op.startswith('cbz x19, '):
            pass  # 原始失败路径：已分配的实例非空，执行析构。
        elif op.startswith(('adr', 'nop', 'mov ', 'bl ', 'str x', 'ldr x')):
            pass
        else:
            raise AssertionError(op)
    raise AssertionError('GetInstance 持锁区未退出')


@unittest.skipUnless(IMAGE.is_file() and shutil.which('dump.erofs') and shutil.which(OBJDUMP), '需系统镜像和反汇编工具')
class VipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + VIP, IMAGE])
        cls.result = TRANSFORMS.get(VIP, bytes)(cls.source)
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'vip.so'
            path.write_bytes(cls.result)
            asm = subprocess.check_output([OBJDUMP, '-d', '--start-address=0x409c',
                                           '--stop-address=0x41a0', path], text=True)
        cls.code = {}
        for line in asm.splitlines():
            if m := re.match(r'^\s*([0-9a-f]+):\s+[0-9a-f]{8}\s+(.+)', line):
                op = m[2].partition('//')[0].partition('<')[0]
                cls.code[int(m[1], 16)] = ' '.join(op.split())

    def test_enoent_retries_are_bounded(self):
        fd, calls, exit_pc = probe(self.code, -1, 2)
        self.assertEqual((calls, exit_pc), (1, 0x4150))
        for _ in range(256):
            fd, calls, exit_pc = probe(self.code, fd, 2)
            self.assertEqual((calls, exit_pc), (0, 0x4180))
            self.assertLess(fd, 0)
        self.assertEqual(probe(self.code, fd, 0), (17, 1, 0x4104))

    def test_repeated_absence_and_recovery(self):
        fd = -1
        attempts = []
        for i in range(515):
            fd, calls, exit_pc = probe(self.code, fd, 2 if i < 514 else 0)
            if calls:
                attempts.append(i)
        self.assertEqual(attempts, [0, 257, 514])
        self.assertEqual((fd, exit_pc), (17, 0x4104))
        self.assertEqual(self.code[0x40f4], 'bl 4790')
        self.assertEqual(self.code[0x40fc], 'bl 4740')
        self.assertEqual(self.code[0x4100], 'str x19, [x20, #48]')

    def test_descriptor_zero_and_positive_are_reused(self):
        for fd in (0, 17):
            self.assertEqual(probe(self.code, fd, 2), (fd, 0, 0x4104))

    def test_reject_drift_and_reapplication(self):
        for bad in (self.source[:-1], self.result):
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                TRANSFORMS[VIP](bad)

    def test_temporary_error_does_not_disable_vip(self):
        for error in (4, 11, 13, 24):
            self.assertEqual(probe(self.code, -1, error), (-1, 1, 0x4150))
        self.assertEqual(probe(self.code, -1, 0), (17, 1, 0x4104))

    def test_unchanged_lock_logging_and_ioctl(self):
        self.assertEqual(len(self.result), len(self.source))
        for start, end in ((0, 0x40cc), (0x4104, 0x4128), (0x4150, len(self.source))):
            self.assertEqual(self.source[start:end], self.result[start:end])
