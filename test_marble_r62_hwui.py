"""锁屏液态大时钟 r62 补丁校验、逐指令断言与反例测试。这里没有真机像素断言。"""
from hashlib import sha256
from io import BytesIO
import json
from struct import unpack_from
from unittest import TestCase
from zipfile import ZipFile

from build_marble_glass import BASE, ROOT
from marble_image import Image
import marble_hwui_r62 as audit


class ClockTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ui = (ROOT / 'face60/SystemUI.apk').read_bytes()
        r61_image = Image(ROOT / 'r61-marble')
        cls.magic = r61_image.dump(audit.face.JAR)
        cls.r59_library = Image(BASE).dump(audit.hwui.PATH)
        cls.r61_library = r61_image.dump(audit.hwui.PATH)
        cls.library = audit.patch(cls.r61_library)

    def test_clock_chain_with_original_apk(self):
        self.assertEqual(self.ui, Image(BASE).dump(audit.SYSTEMUI))
        audit.verify(self.ui, self.magic, self.library)
        with ZipFile(BytesIO(self.ui)) as apk:
            config = apk.read('assets/business_config.json')
            self.assertEqual(sha256(config).hexdigest(),
                             '587cab2216f223dbfad6aaa6b48fc1988efdaf65c6f7916e6b62b92bfefa7a77')
            groups = json.loads(config)
        self.assertEqual(len(groups), 8)
        for name, group in groups.items():
            # 原件中四套透明主题使用液态参数，另四套非透明主题将四个参数全部置零。
            glass = [0.5, 0.5, 0.5, 2.0] if name.startswith('transparent_') else [0, 0, 0, 0]
            for kind in ('long_clock_config', 'short_clock_config'):
                params = group[kind]
                self.assertEqual(params['shape'], 'Text')
                self.assertGreater(params['alpha'], 0)
                self.assertGreater(params['opacity'], 0)
                self.assertEqual([params[k] for k in ('refractor', 'depth', 'dispersion', 'thickness')], glass)

    def test_r62_patch_minimal_diff_and_rejects_wrong_base(self):
        self.assertEqual(audit.hwui.patch(self.r59_library), self.r61_library)
        self.assertEqual(sha256(self.library).hexdigest(), audit.TARGET)
        self.assertEqual(audit.ORIGINAL.keys(), audit.REPLACEMENTS.keys())
        self.assertEqual(len(self.library), len(self.r61_library))
        # 验证相对 r61 仅修改了 REPLACEMENTS 声明的指令范围，其余所有字节零变化。
        changed_offsets = {
            index & ~3
            for index, (old, new) in enumerate(zip(self.r61_library, self.library, strict=True))
            if old != new
        }
        self.assertEqual(changed_offsets, set(audit.REPLACEMENTS))
        # 拒绝未打 r61 补丁的 r59 源文件以及已打过 r62 补丁的重复输入。
        for bad in (self.r59_library, self.library):
            with self.assertRaises(ValueError):
                audit.patch(bad)
        for bad in (self.r59_library, self.r61_library):
            with self.assertRaises(ValueError):
                audit.verify(self.ui, self.magic, bad)

    def test_r62_ahb_mapping_foreground_fallback_and_r61_guards(self):
        # 保留 r61 既有保护（空表面检查与文字原图/滤镜缓冲安全创建）。
        for pc in (0x456a98, 0x456bd0, 0xa04e44):
            self.assertEqual(unpack_from('<I', self.library, pc)[0], 0x52800024)
        for pc, expected in ((0x4567e0, '1f190071'), (0x456880, '09054239'), (0x449060, '1f050239'),
                             (0xaa438c, 'a080ff17'), (0xaa4390, '09050239'), (0xa04e50, '8afbef17')):
            self.assertEqual(self.library[pc:pc + 4].hex(), expected)
        # r62 AHB 映射：仅改 desc.format([sp+0x44])=1，保留 w25=0x38，仍走 AHardwareBuffer_allocate。
        self.assertEqual(unpack_from('<I', self.library, 0xa9a0c0)[0], audit.hwui.compare_imm32(25, 0x38))
        self.assertEqual(unpack_from('<I', self.library, 0xa9a0c8)[0], audit.hwui.move_imm32(8, 1))
        self.assertEqual(unpack_from('<I', self.library, 0xa9a0cc)[0], audit.store32(8, audit.SP, 0x44))
        self.assertEqual(unpack_from('<I', self.library, 0xa9a0d0)[0],
                         audit.hwui.branch(0xa9a0d0, 0xd4ad10, link=True))
        self.assertEqual(unpack_from('<I', self.library, 0xa9a0d4)[0], audit.hwui.branch(0xa9a0d4, 0xa9a0b8))
        # r62 前景安全回退：x19==0 清 w23 跳 0x45746c；x19!=0 且着色器为空清 w23 跳 0x457460 保引用平衡。
        self.assertEqual(unpack_from('<I', self.library, 0x45745c)[0], audit.hwui.branch(0x45745c, 0xa9a0d8))
        self.assertEqual(unpack_from('<I', self.library, 0xa9a0d8)[0],
                         audit.hwui.compare_branch(0xa9a0d8, 0xa9a0f0, 19))
        self.assertEqual(unpack_from('<I', self.library, 0xa9a0e8)[0], audit.move32(23, audit.ZR))
        self.assertEqual(unpack_from('<I', self.library, 0xa9a0ec)[0], audit.hwui.branch(0xa9a0ec, 0x457460))
        self.assertEqual(unpack_from('<I', self.library, 0xa9a0f0)[0], audit.move32(23, audit.ZR))
        self.assertEqual(unpack_from('<I', self.library, 0xa9a0f4)[0], audit.hwui.branch(0xa9a0f4, 0x45746c))
        # 校验 SurfaceFlinger 二进制中的文本液态玻璃着色器同样仅采样 SDF 的 .a 通道。
        sf = Image(BASE).dump('system/bin/surfaceflinger')
        self.assertIn(b'-pow(sdfImage.eval(p).a, 0.8)', sf)

    def test_foreground_and_background_independent(self):
        for pc in (0x456d9c, 0x448ffc, 0x49cd1c, 0x6df3b4, 0x6df420, 0x6df4c4, 0xa9a0d0, 0x4574cc,
                   0x9f0c64, 0x9f426c):
            library = bytearray(self.library)
            library[pc] ^= 1
            with self.assertRaisesRegex(ValueError, f'图形调用不符 {pc:#x}'):
                audit.verify(self.ui, self.magic, library)
        for pc in (0x45745c, 0x49cf50, 0xa9a0c4, 0xa9a0cc, 0xa9a0e8, 0xa9a0f4):
            library = bytearray(self.library)
            library[pc] ^= 1
            with self.assertRaisesRegex(ValueError, f'时钟补丁指令不符 {pc:#x}'):
                audit.verify(self.ui, self.magic, library)
        broken = self.library.replace(b'-pow(sdfImage.eval(p).a, 0.8)', b'-pow(sdfImage.eval(p).r, 0.8)', 1)
        with self.assertRaisesRegex(ValueError, '前景文字掩码通道变化'):
            audit.verify(self.ui, self.magic, broken)
