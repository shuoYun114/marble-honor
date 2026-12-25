"""用 r45 真机传感器表及系统归档验证抬起唤醒适配。"""

from io import BytesIO
from pathlib import Path
import shutil
import struct
import subprocess
import unittest
from zipfile import ZipFile

import r46_brightness
from r46_pickup import patch_pickup


R45 = Path(__file__).parent / 'work/dsu/r45'
SENSORS = R45 / 'live-sample/sensors_touch_settings.txt'
PICKUP = 33171036


@unittest.skipUnless((R45 / 'system.img').is_file() and shutil.which('dump.erofs'), '需 r45 系统镜像')
class PickupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = r46_brightness.PATH
        data = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + path, R45 / 'system.img'])
        # 精确偏移是抬起补丁所在阶段的约束，最后的双击补丁会重排 DEX 索引并逐类对照。
        with ZipFile(BytesIO(patch_pickup(data))) as jar:
            cls.dex = jar.read('classes.dex')
            cls.bad_file = jar.testzip()
        with ZipFile(BytesIO(r46_brightness.patch_brightness(data))) as before:
            cls.original = before.read('classes.dex')

    @unittest.skipUnless(SENSORS.is_file(), '需 r45 传感器现场记录')
    def test_wakeup_sensor_present(self):
        self.assertRegex(SENSORS.read_text(), rf'pickup +Wakeup +\|.*xiaomi.sensor.pickup\({PICKUP}\).*flags: 0x00000007')

    def test_register_android_wakeup_sensor(self):
        listener = self.dex[0x4d930c:0x4d93dc]
        self.assertIn(struct.pack('<I', PICKUP), listener)
        self.assertIn(bytes.fromhex('6e30 e705'), listener)  # getDefaultSensor(int, boolean)
        self.assertIn(bytes.fromhex('6e54 ed05'), listener)  # registerListener(..., handler)
        self.assertIn(bytes.fromhex('6e30 ef05'), listener)  # 仅移除抬起传感器
        self.assertNotIn(bytes.fromhex('6e40 4ada'), listener)
        self.assertEqual(struct.unpack_from('<H', self.dex, 0x4d9300)[0], 5)

    def test_sensor_callback(self):
        callback = self.dex[0x4d8160:0x4d81de]
        self.assertIn(struct.pack('<I', PICKUP), callback)
        self.assertIn(bytes.fromhex('7110 bca2'), callback)  # 用户开关
        self.assertIn(bytes.fromhex('7120 caa2'), callback)  # 原厂唤醒入口
        self.assertIn(bytes.fromhex('7120 c2a2'), callback)  # 原厂接近事件

    def test_callback_guards_return_without_proximity(self):
        code = struct.unpack_from('<63H', self.dex, 0x4d8160)
        self.assertEqual(code[0x1e:0x22], (0x15, 0x3f80, 0x2d, 4))
        for pc, op in ((0x16, 0x38), (0x1c, 0x39), (0x22, 0x39)):
            self.assertEqual(code[pc], op)
            self.assertEqual(code[pc + code[pc + 1]], 0x0e)
        self.assertEqual(code[0x10:0x12], (0x3033, 0x1c))
        self.assertEqual(code[0x2c:0x30], (0x2d, 0x104, 0x3a, 11))
        self.assertEqual(code[0x34:0x39], (0x2e, 4, 0x3b, 3, 0x1112))

    def test_listener_lifecycle(self):
        code = struct.unpack_from('<104H', self.dex, 0x4d930c)
        self.assertEqual(code[0x32], 0x1212)  # getDefaultSensor 的 wakeUp 参数
        self.assertEqual(code[0x37:0x39], (0x238, 0x30))
        self.assertEqual(code[0x67], 0x0e)
        for pc, op in ((0x3d, 0x338), (0x43, 0x339)):
            self.assertEqual(code[pc], op)
            self.assertEqual(pc + code[pc + 1], 0x53)
        self.assertEqual(self.dex[0x4d8cbc:0x4d8cc0], bytes(4))

    def test_proximity_unsubscribe_does_not_remove_pickup(self):
        self.assertEqual(self.dex[0x4d9098:0x4d909e], bytes.fromhex('6e30 ef05 6700'))

    def test_brightness_and_other_methods_intact(self):
        self.assertIsNone(self.bad_file)
        self.assertEqual(self.dex[0x34a940:0x34a944], bytes(4))
        restored = bytearray(self.dex)
        for start, end in ((8, 32), (0x4d8160, 0x4d81de), (0x4d8cbc, 0x4d8cc0),
                           (0x4d9098, 0x4d909e), (0x4d9300, 0x4d9302), (0x4d930c, 0x4d93dc)):
            restored[start:end] = self.original[start:end]
        self.assertTrue(restored == self.original)
