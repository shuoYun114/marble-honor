"""对真实 ELF 核验文本掩码、分配失败后的控制流和文件边界。"""
import hashlib
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest

import marble_hwui_r61 as hwui
from stage_r50_system import read

ROOT = Path(__file__).resolve().parent
IMAGE = ROOT / 'linux-dsu/r59-connect/system.img'
ANALYSIS = ROOT / '.r63-analysis'


def read_baseline(image: Path, entry: str, extracted: str) -> bytes:
    if image.is_file() and os.access(image, os.R_OK):
        return read(image, entry)
    if (ANALYSIS / extracted).is_file():
        return (ANALYSIS / extracted).read_bytes()
    return (ROOT / '.r62-analysis' / extracted).read_bytes()


# 独立记录每条补丁指令的预期反汇编。分支入口、内部跳转和续接地址均锁定。
EXPECTED = """
456a80 bl d499b0
456bb8 bl d499b0
a844e0 b a845dc
a845d8 b a84670
a845dc ldr x26, [sp, #88]
a845e0 cbz x26, a845ec
a845e4 ldr x19, [x27, #3128]
a845e8 b a844e4
a845ec str xzr, [x25]
a845f0 b a84940
a845f4 ldr x23, [sp, #88]
a845f8 cbnz x23, a84604
a845fc mov x19, xzr
a84600 b a84914
a84604 ldr x8, [x27, #3128]
a84608 b a84844
a8460c ldr x9, [sp, #8]
a84610 cbz x9, a8461c
a84614 mov w9, #0x1
a84618 b aa4390
a8461c b aa4390
a8475c cbz x26, a845ec
a84774 cbz x20, a845fc
a847a0 cbz x20, a845fc
a84840 b a845f4
a9a084 b.lt a9a0fc
a9a08c b.lt a9a0fc
a9a090 cbz x22, a9a0fc
a9a0b4 b a9a0c0
a9a0bc b a9a0fc
a9a0c0 cmp w25, #0x38
a9a0c4 b.eq a9a0d0
a9a0c8 bl d4ad10
a9a0cc b a9a0b8
a9a0d0 ldp w0, w1, [sp, #56]
a9a0d4 add x8, sp, #0x78
a9a0d8 bl d499b0
a9a0dc add x8, sp, #0x10
a9a0e0 add x2, sp, #0x78
a9a0e4 mov x0, x22
a9a0e8 mov w1, #0x1
a9a0ec mov w3, #0x1
a9a0f0 mov x4, xzr
a9a0f4 bl a04e40
a9a0f8 b a9a244
a9a3d8 b a9a404
a9a3f4 ldr x0, [sp, #96]
a9a3f8 cbz x0, a9a0fc
a9a3fc bl d49c20
a9a400 b a9a0fc
a9a404 mov x0, x26
a9a408 cbnz x26, a9a3dc
a9a40c ldp w8, w9, [x21, #12]
a9a410 umull x8, w8, w9
a9a414 lsl x8, x8, #2
a9a418 b a9a458
aa438c b a8460c
"""
EXPECTED = {int(address, 16): op for address, op in (
    line.split(maxsplit=1) for line in EXPECTED.strip().splitlines()
)}
RANGES = (
    (0x448f38, 0x449064), (0x4567d0, 0x4574d0), (0x45e504, 0x45e54c),
    (0x5d32ec, 0x5d3350), (0x6df2c0, 0x6df690), (0x9eb32c, 0x9ec2c4),
    (0x9ef114, 0x9ef860), (0x9efd40, 0x9efe50), (0x9f4190, 0x9f4270), (0x9f4cd8, 0x9f4de4),
    (0x9f062c, 0x9f0ccc), (0x9fc8b4, 0x9fcd8c), (0x9feb48, 0x9feb70),
    (0xa00130, 0xa0168c), (0xa017c0, 0xa01da0), (0xa04e40, 0xa04e54),
    (0xa99664, 0xa996cc), (0xb07bb0, 0xb07cd8), (0xd499b0, 0xd499c0),
    (0xd49af0, 0xd49b00), (0xd4be20, 0xd4be30),
    (0x6045a4, 0x604c10), (0x7cc644, 0x7cc7c4),
    (0xa843c4, 0xa84970), (0xa99ec0, 0xa9a49c), (0xaa40e4, 0xaa4970),
)


class HwuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        cls.root = Path(root.name)
        cls.source = read_baseline(IMAGE, hwui.PATH, 'r59_libhwui.so')
        cls.patched = hwui.patch(cls.source)
        cls.objdump = next((tool for tool in ('aarch64-linux-gnu-objdump', 'llvm-objdump', 'objdump')
                            if shutil.which(tool)), 'objdump')
        cls.old = cls.disassemble(cls.source)
        cls.new = cls.disassemble(cls.patched)

    @classmethod
    def disassemble(cls, data):
        library = cls.root / 'libhwui.so'
        library.write_bytes(data)
        result = {}
        for start, stop in RANGES:
            output = subprocess.check_output(
                [cls.objdump, '-d', '--no-show-raw-insn', f'--start-address={start:#x}',
                 f'--stop-address={stop:#x}', library], text=True,
            )
            for address, asm in re.findall(r'^\s*([0-9a-f]+):\s+(.+)$', output, re.M):
                asm = ' '.join(asm.split('<')[0].split('//')[0].split())
                if asm.startswith(('b ', 'bl ', 'cbz ', 'cbnz ', 'b.', 'tbz ', 'tbnz ')):
                    asm = re.sub(r'\b0x([0-9a-f]+)$', r'\1', asm)
                # 统一 GNU 和 LLVM 的地址、立即数与内存偏移表示。
                asm = re.sub(r'(\[.*?, #-?)0x([0-9a-f]+)', lambda m: f'{m[1]}{int(m[2], 16)}', asm)
                if asm.startswith(('tbz ', 'tbnz ')):
                    asm = re.sub(r'#0x([0-9a-f]+),', lambda m: f'#{int(m[1], 16)},', asm)
                if cls.objdump == 'llvm-objdump' and asm.startswith(('add ', 'cmp ', 'mov ')):
                    asm = re.sub(r'#([0-9]+)$', lambda m: f'#{int(m[1]):#x}', asm)
                if cls.objdump == 'llvm-objdump' and asm.startswith('mov w'):
                    asm = re.sub(r'#-0x([0-9a-f]+)$',
                                 lambda m: f'#{(0x100000000 - int(m[1], 16)) & 0xffffffff:#x}', asm)
                result[int(address, 16)] = asm
        return result

    def test_text_and_jfa_bindings(self):
        # 两个着色器的输入来源不同。按静态对象的槽位追到真正的文字程序。
        sites = """
4567e0 cmp w8, #0x6
4567e4 b.ne 456978
456870 ldr x9, [x8, #112]
456874 fadd s12, s1, s0
456878 fadd s11, s10, s0
456880 ldrb w9, [x8, #129]
456894 ldr x26, [x8, #120]
4568ac ldr x27, [x8, #112]
456aa8 bl 603c78
456b20 str x25, [x20, #120]
456be0 bl 603c78
456c5c str x24, [x20, #112]
456c94 cbz x25, 457048
456c98 cbz x24, 457048
456c9c mov x0, x25
456cd4 str xzr, [sp, #1112]
456cd8 str xzr, [sp, #1104]
456ce4 mov w2, #0x1
456cec bl 507e6c
456d88 strb w19, [x8, #128]
456d9c bl 459c30
456dc8 strb wzr, [x8, #128]
456e24 mov x0, x25
456e28 bl 66e648
456e38 str x24, [sp, #552]
456e50 bl 6df2c0
448fa0 ldr x19, [x8, #112]
448ffc bl 6df2c0
6df324 mov w8, #0x3f800000
6df32c stp q2, q2, [x29, #-64]
6df330 stur w8, [x29, #-52]
6df3b4 bl b5c698
6df420 bl 5ac020
6df488 stp xzr, xzr, [sp, #48]
6df490 mov w2, #0x1
6df494 bl 507e6c
6df4a0 ldr x1, [x19]
6df4c4 bl 45e504
45e520 cbz x1, 45e54c
45e548 bl 4cc734
4572d8 ldr x0, [x10, #112]
457328 bl 66e648
457340 b.eq 45737c
45746c ldr x20, [sp, #1008]
457484 str x20, [sp, #464]
4574b8 add x4, sp, #0x1d0
4574cc bl 9f062c
9fcca4 add x1, x1, #0x69c
9fcca8 ldr x21, [x21, #1568]
9efd58 ldr x1, [x1, #1568]
9efe4c str x8, [x9, #64]
9f0670 ldr x19, [x8, #64]
9f0694 mov x23, x4
9f0844 ldr x0, [x23]
9f085c bl 4d1c2c
9f0868 add x1, x1, #0x6c0
9f0870 bl 4c4438
9f0890 str x10, [x9, x8, lsl #3]
9f0c80 bl 4c3680
9f0cc8 bl 4456b0
9fc8bc add x1, x1, #0x83e
9fc8c0 ldr x21, [x21, #1352]
9eb3dc cmp w23, #0x3
9eb3e0 b.eq 9eb508
9eb508 tbz w24, #0, 9eb5a8
9eb5a8 tbz w22, #0, 9eb6a4
9eb5ac tbz w21, #0, 9eb7f8
9eb804 ldr x1, [x1, #1352]
9eb80c add x2, x2, #0x9db
9ebd38 mov x27, x4
9ebec4 bl 9eb32c
9ec278 ldr x0, [x27]
9ec290 bl 4d1c2c
9ec29c add x1, x1, #0x6c0
9ec2a4 bl 4c4438
9ec2c0 str x10, [x9, x8, lsl #3]
9ef154 mov x24, x4
9ef24c str x24, [sp, #48]
9ef7c0 ldr x24, [sp, #48]
9ef7d8 ldr x27, [x24]
9ef7f4 str x27, [sp, #208]
9ef824 add x4, sp, #0xd0
9ef85c bl 9ebcf4
9f41ac bl a00130
9f41ec ldr x23, [sp, #256]
9f420c str x23, [sp, #104]
9f4248 add x4, sp, #0x68
9f426c bl 9ef114
9f4cf0 bl a00130
9f4cf4 ldr x25, [sp, #464]
9f4d6c str x25, [sp, #248]
9f4d94 add x4, sp, #0xf8
9f4de0 bl 9ef114
9fcd6c add x1, x1, #0xb30
9fcd70 ldr x21, [x21, #1680]
9feb5c ldr x1, [x1, #1680]
a001a8 b a007e4
a004d4 bl a012a0
a009e4 bl a00d94
a00e04 bl d499b0
a00e24 bl a04e40
a00e44 bl a04e40
a00e64 bl a04e40
a00e74 mov w0, #0xffff0000
a00eb0 mov w1, #0xff0000ff
a00f30 mov w0, #0xff000000
a00f6c mov w1, #0xffffffff
a01010 bl a017c0
a01058 bl a017c0
a01314 bl d499b0
a01338 bl a04e54
a0135c bl a04e54
a01380 bl a04e54
a0152c bl a017c0
a01574 bl a017c0
a01608 bl d49af0
a0167c bl 4cc734
a01688 bl b6d418
a01808 mov x19, x2
a0180c mov x21, x1
a01810 mov x20, x0
a01834 ldr x0, [x19]
a01854 bl 6b47c0
a01870 bl 4d1c2c
a01a74 bl b6d418
a01a9c add x1, x1, #0x29d
a01aa4 bl 4c4438
a01b60 add x1, x1, #0x1bb
a01b68 bl 4c4438
a01d6c str x8, [x20]
a01d9c str x26, [x21]
a010ec bl d49af0
a01160 bl 4cc734
"""
        for line in sites.strip().splitlines():
            pc, op = line.split(maxsplit=1)
            with self.subTest(pc=pc):
                self.assertEqual(self.new[int(pc, 16)], op)
        for pc, name in [(0xc26c0, b'sdfImage'), (0x8d29d, b'inputTexture'), (0x9e1bb, b'inputTexture2'),
                         (0xd99db, b'backgroundGlassEffect_s3_e0_l1_sh0'),
                         (0x99418, b'UnifiedRender: foregroundGlassEffect error: %s')]:
            self.assertEqual(self.patched[pc:pc + len(name) + 1], name + b'\0')
        programs = {}
        for start, end, digest in (
            (0x4d69c, 0x4e7b4, '0b8b8a7faa61892ee450ee743298034251fe6d7873a7bca4a424e565f729810e'),
            (0x6783e, 0x68f7c, '26a287c913a8163e7f19070ea0e269582296903029c05c5e0b0388fd63c9fddd'),
            (0x8cb30, 0x8d26b, '9e99ba76ce68ffa1c81299379fc84b25152d56277784bfa6d2ad65dd72728db2'),
        ):
            self.assertEqual(self.patched.index(0, start), end)
            program = self.patched[start:end]
            self.assertEqual(hashlib.sha256(program).hexdigest(), digest)
            programs[start] = program.decode()
        text = programs[0x4d69c]
        for code in ('-pow(sdfImage.eval(p).a, 0.8)', 'if (dist < 0.0)', 'lens += highrefract(normal)',
                     'lambert(normal, dist, uv)', 'return vec4(color, alpha)', 'return vec4(0)'):
            self.assertIn(code, text)
        self.assertEqual(re.findall(r'sdfImage[.]eval.*?[.]([argb]+);', programs[0x6783e]), ['a', 'a'])
        jfa = programs[0x8cb30]
        for code in ('inputTexture.eval(fragCoord).r > 0.', 'candidate.rg', 'pixel.b * distance',
                     'inputTexture.eval(fragCoord).rg', 'vec4(dist) * inputTexture2.eval(fragCoord).r'):
            self.assertIn(code, jfa)

    def test_glass_pixels_and_vulkan_shader(self):
        # 用原库的文字程序做标准动态范围回放。只转换 SkSL 的语法和坐标约定，
        # dstHdrRatio 固定为 1，两个色彩空间转换函数不会执行。
        src = self.patched[0x4d69c:0x4e7b4].decode()
        for old, new in (('uniform shader', 'uniform highp sampler2D'), ('layout(color) ', ''),
                         ('float2', 'vec2'), ('float3', 'vec3'), ('vec4 main(', 'vec4 glass('),
                         ('sdfImage.eval(p)', 'texture(sdfImage, p/iResolution)'),
                         ('iImage.eval(lens * iResolution.xy)', 'texture(iImage, lens)'),
                         (', 4);', ', 4.);'), (', 2),', ', 2.),')):
            src = src.replace(old, new)
        src = '''precision highp float;
            precision highp int;
            vec3 toLinearSrgb(vec3 c) { return c; }
            vec3 fromLinearSrgb(vec3 c) { return c; }
            uniform bool probe;
            layout(location=0) out vec4 pixel;
        ''' + src + '''
            void main() {
                pixel = probe ? texture(sdfImage, gl_FragCoord.xy/iResolution) : glass(gl_FragCoord.xy);
            }
        '''
        test = self.root / 'glass'
        subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', ROOT / 'r61-checks/round2-glass.c',
                        '-lEGL', '-lGLESv2', '-o', test], check=True)
        subprocess.run([test], text=True, input='#version 300 es\n' + src, check=True,
                       env=dict(os.environ, EGL_PLATFORM='surfaceless', LIBGL_ALWAYS_SOFTWARE='1'))
        # 对同一段计算另做 Vulkan 的编译和字节码校验，不能替代真机执行。
        shader, binary = self.root / 'text.frag', self.root / 'text.spv'
        shader.write_text('#version 450\n' + src)
        subprocess.run(['glslangValidator', '-V', '-R', '--auto-map-bindings', shader, '-o', binary], check=True)
        subprocess.run(['spirv-val', '--target-env', 'vulkan1.0', binary], check=True)

    def test_previous_and_each_reverted_format_lose_red(self):
        # 用首轮成品摘要约束反例。白色覆盖样本只检验格式能否保存红色，
        # 真实文字程序对黑色数字也应按透明度取样，不能用红色判断有无字形。
        previous = bytearray(self.patched)
        for pc, word in {0x456a80: 0x9423cc1c, 0x456bb8: 0x9423cbce, 0xa9a0d8: 0x940abe86,
                         0xa9a404: 0xb400007a, 0xa9a408: 0xaa1a03e0, 0xa9a40c: 0x17fffff4,
                         0xa9a410: 0x2941a6a8, 0xa9a414: 0x9ba97d08}.items():
            struct.pack_into('<I', previous, pc, word)
        self.assertEqual(hashlib.sha256(previous).hexdigest(),
                         'b9cf8755d7eca975bd9022e9519062c41aff9aef15d0ca8de0b5a7298d766d0b')
        old = self.disassemble(previous)
        # 跟踪两个重载的跳转表。两参入口在栈上创建空颜色空间，调用方不用传 x2。
        self.assertEqual(self.new[0xd499b4], 'ldr x17, [x16, #1800]')
        self.assertEqual(self.new[0xb07bd0], 'str xzr, [sp]')
        self.assertEqual(self.new[0xb07bd4], 'mov x2, sp')
        self.assertEqual(self.new[0xb07bd8], 'bl d4be20')
        self.assertEqual(self.new[0xd4be24], 'ldr x17, [x16, #2368]')
        self.assertEqual(old[0xd49af4], 'ldr x17, [x16, #1960]')
        relocs = subprocess.check_output(['readelf', '-rWC', self.root / 'libhwui.so'], text=True)
        for got, dest, name in [('e68708', 'b07bb0', 'MakeN32Premul'), ('e69940', 'b07c94', 'MakeN32Premul'),
                                ('e687a8', '5d32ec', 'MakeA8')]:
            self.assertRegex(relocs, rf'{got} .*JUMP_SLOT +0+{dest} SkImageInfo::{name}\(')
        formats = {'bl d49af0': (0x5d3324, 0x5d3328), 'bl d499b0': (0xb07ccc, 0xb07cd0)}
        for pc in (0x456a80, 0x456bb8, 0xa9a0d8):
            reverted = bytearray(self.patched)
            reverted[pc:pc + 4] = previous[pc:pc + 4]
            for phase, asm in [('首轮', old), ('本轮', self.new), ('撤回', self.disassemble(reverted))]:
                with self.subTest(pc=hex(pc), phase=phase):
                    color, alpha = formats[asm[pc]]
                    self.assertEqual(asm[alpha], 'mov w2, #0x2')
                    keeps_red = {'mov w1, #0x1': False, 'mov w1, #0x4': True}[asm[color]]
                    self.assertEqual(keeps_red, phase == '本轮')
                    if phase != '本轮':
                        with self.assertRaises(AssertionError):
                            self.assert_instructions(asm, [pc])

    def test_original_failure(self):
        for address, instruction in {
            0xa8444c: 'cmp w19, #0x6',
            0xa84454: 'mov w11, #0x38',
            0xa844f8: 'str x26, [x23]',
            0xa8475c: 'cbz x26, a8476c',
            0xa8476c: 'ldr x8, [x26, #16]',
            0xa9a0b4: 'bl d4ad10',
            0xa9a218: 'bl 6045a4',
            0x60492c: 'bl 7cc644',
            0x7cc6fc: 'cmp w1, #0x38',
            0x7cc700: 'b.eq 7cc7a0',
            0x7cc7b4: 'mov w9, #0x8229',
            0x6048a0: 'bl 7c4e58',
            0x60464c: 'bl 6049d0',
            0x604aa8: 'b.eq 604ba8',
            0x604ba8: 'mov w21, #0x9',
            0x6047e8: 'mov w4, #0x1',
            0xa9a098: 'stp xzr, xzr, [sp, #88]',
            0xa9a2b8: 'stp x26, x19, [x21, #24]',
            0xa9a458: 'str x8, [x21, #72]',
            0xa99668: 'cbz x0, a99670',
            0xa9966c: 'bl d49c20',
            0xa9969c: 'ldr x19, [x19, #32]',
            0xa996ac: 'bl a092c0',
            0xa04e50: 'b 603c78',
            0xa9a248: 'cbz x19, a9a3f4',
        }.items():
            with self.subTest(address=hex(address)):
                self.assertEqual(self.old[address], instruction)

    def test_elf_and_target(self):
        self.assertEqual(hashlib.sha256(self.source).hexdigest(), hwui.SOURCE)
        self.assertEqual(hashlib.sha256(self.patched).hexdigest(), hwui.TARGET)
        self.assertEqual(len(self.patched), len(self.source))
        self.assertEqual(self.patched[:16], b'\x7fELF\x02\x01\x01' + self.source[7:16])
        self.assertEqual(struct.unpack_from('<H', self.patched, 18)[0], 183)
        library = self.root / 'libhwui.so'
        headers = []
        for data in (self.source, self.patched):
            library.write_bytes(data)
            headers.append(subprocess.check_output(['readelf', '-WhlS', library]))
        self.assertEqual(*headers)
        self.assertRegex(headers[0], rb'\.text\s+PROGBITS\s+0000000000400000\s+400000\s+948444\b')
        recovered = bytearray(self.patched)
        for address in EXPECTED:
            recovered[address:address + 4] = self.source[address:address + 4]
        self.assertEqual(recovered, self.source)

    def assert_instructions(self, actual, addresses):
        self.assertEqual({pc: actual[pc] for pc in addresses}, {pc: EXPECTED[pc] for pc in addresses})

    def test_instructions_and_targets(self):
        self.assertEqual(set(EXPECTED), set(hwui.ORIGINAL))
        self.assertEqual(set(EXPECTED), set(hwui.REPLACEMENTS))
        self.assert_instructions(self.new, EXPECTED)
        self.assertEqual(self.new[0xa84940], 'ldr x8, [x28, #40]')
        self.assertEqual(self.new[0xa8496c], 'ret')
        self.assertEqual(self.new[0xaa4398], 'cbnz x21, aa4878')
        self.assertEqual(self.new[0xa9a41c], 'ldr x0, [x21, #32]')

    def test_reject_modified_source_at_every_site(self):
        raw = bytearray(self.source)
        for pc in EXPECTED:
            with self.subTest(address=hex(pc)):
                raw[pc] ^= 1
                with self.assertRaisesRegex(ValueError, hex(pc)):
                    hwui.patch(bytes(raw))
                raw[pc] ^= 1

    def test_revert_each_subpatch_breaks_disassembly_check(self):
        for group in (hwui.GUARDS, hwui.TEXT_SURFACE, hwui.RELEASE, hwui.LAYER):
            with self.subTest(address=hex(next(iter(group)))):
                broken = bytearray(self.patched)
                for pc in group:
                    broken[pc:pc + 4] = self.source[pc:pc + 4]
                with self.assertRaises(AssertionError):
                    self.assert_instructions(self.disassemble(broken), group)
