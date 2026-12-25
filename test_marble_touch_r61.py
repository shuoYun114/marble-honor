"""在真实服务 JAR 和可控的两条触控通道上验证 r61。"""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import shutil
from struct import unpack_from
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

import marble_touch_r61 as touch
import test_marble_touch_pending as pending_tests
import test_marble_touch_wake as wake_tests
from stage_r50_system import read
from test_marble_r61_hwui import ANALYSIS, IMAGE, ROOT, read_baseline
from test_r49_doubletap import methods


class TouchReplayTests(wake_tests.WakeTests):
    @classmethod
    def setUpClass(cls):
        with patch.object(wake_tests, 'SOURCE', touch.HERE / 'MarbleTouch.java'), \
                patch.object(pending_tests.serial, 'STUBS', touch.CANDIDATE_STUBS):
            super().setUpClass()

    def channel_replay(self, name, old=False):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            node = root / 'gesture_double_tap_enabled'
            if name in {'node_failure', 'node_readback'}:
                node.symlink_to('/dev/full' if name == 'node_failure' else '/dev/null')
            else:
                node.write_text('0')
            # 仅把设备文件路径指向测试夹具，保留生产队列及读写逻辑。
            source = touch.wake.HERE if old else touch.HERE
            java = (source / 'MarbleTouch.java').read_text()
            production_node = '"/sys/class/touch/touch_dev/gesture_double_tap_enabled"'
            self.assertEqual(java.count(production_node), 1)
            entry = root / 'MarbleTouch.java'
            entry.write_text(java.replace(production_node, json.dumps(str(node))))
            subprocess.run(['javac', '--release', '11', '-cp', self.root, '-d', root,
                            entry, touch.HERE / 'TouchChannelsTest.java'], check=True)
            result = subprocess.run(['java', '-ea', '-cp', f'{root}:{self.root}',
                                     'com.android.server.policy.TouchChannelsTest', node, name],
                                    timeout=25, text=True, capture_output=True)
            if old:
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('节点写入后跳过 HAL', result.stderr)
                self.assertEqual(node.read_text(), '1')
            else:
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_old_reproduces_sysfs_shortcut(self):
        self.channel_replay('both', old=True)

    def test_lunaris_notify_wake_and_user_setting(self):
        self.channel_replay('lunaris')

    def test_lunaris_recovery_concurrency_regressions(self):
        for case in ('boot_recovery', 'manual_unconfirmed', 'reject_budget'):
            with self.subTest(case=case):
                self.channel_replay(case)

    def test_r61_both_channels_and_fast_switch(self):
        for case in ('both', 'order'):
            with self.subTest(case=case):
                self.channel_replay(case)

    def test_r61_retries_partial_success(self):
        for case in ('hal_failure', 'hal_readback', 'node_failure', 'node_readback'):
            with self.subTest(case=case):
                self.channel_replay(case)


class TouchArchiveTests(TestCase):
    def test_vendor_touch_binaries(self):
        # 校验 r59-connect/vendor.img 中 4 个触控二进制的调用约定与手势分支，不依赖临时目录。
        tool = shutil.which('aarch64-linux-gnu-objdump') or 'objdump'
        vendor_img = ROOT / 'linux-dsu/r59-connect/vendor.img'
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            vendor_bins = {}
            for name, rel in (
                ('vendor.xiaomi.hw.touchfeature@1.0.so', 'lib64/vendor.xiaomi.hw.touchfeature@1.0.so'),
                ('vendor.xiaomi.hw.touchfeature@1.0-service', 'bin/hw/vendor.xiaomi.hw.touchfeature@1.0-service'),
                ('vendor-oplus-hardware-touch-V2-service-rs', 'bin/hw/vendor-oplus-hardware-touch-V2-service-rs'),
                ('libtouchfeature_hidl_shim.so', 'lib64/libtouchfeature_hidl_shim.so'),
            ):
                dst = tmp_dir / name
                dst.write_bytes(read_baseline(vendor_img, rel, name))
                vendor_bins[name] = dst
            checks = {
                vendor_bins['vendor.xiaomi.hw.touchfeature@1.0.so']: {
                    0xc578: 'writeInt32', 0xc58c: 'writeInt32', 0xc5a0: 'writeInt32', 0xc5d0: 'mov w1, #0x1',
                    0xc848: 'writeInt32', 0xc85c: 'writeInt32', 0xc88c: 'mov w1, #0x2', 0xca10: 'readInt32'},
                vendor_bins['vendor.xiaomi.hw.touchfeature@1.0-service']: {
                    0x3338: 'mov w1, #0x5400', 0x3340: 'stp w22, w21, [sp, #8]', 0x3344: 'str w20, [sp, #16]',
                    0x3348: 'ioctl@plt', 0x3430: 'mov w1, #0x5401', 0x3438: 'stp w21, w20, [sp, #8]',
                    0x343c: 'ioctl@plt', 0x344c: 'ldr w8, [sp, #8]', 0x3454: 'csel w8, w8, w20, ge'},
                vendor_bins['vendor-oplus-hardware-touch-V2-service-rs']: {
                    0x887cc: 'mov w0, wzr', 0x887d0: 'mov w1, #0xe', 0x887dc: 'touchfeature_hidl_set_mode',
                    0x88a58: 'ubfx w2, w23, #1, #1', 0x88a68: 'mov w1, #0xe', 0x88a70: 'touchfeature_hidl_set_mode'},
                vendor_bins['libtouchfeature_hidl_shim.so']: {
                    0xa838: 'ldr x9, [x8, #104]', 0xa840: 'blr x9', 0xaab4: 'mov x8, #0x70'},
            }
            for file, sites in checks.items():
                asm = subprocess.check_output([tool, '-d', '-C', '-j', '.text', '--no-show-raw-insn', file], text=True)
                ops = {int(pc, 16): ' '.join(op.split()) for pc, op in re.findall(r'^\s*([0-9a-f]+):\s+(.+)$', asm, re.M)}
                for pc, instruction in sites.items():
                    with self.subTest(file=file.name, pc=hex(pc)):
                        self.assertIn(instruction, ops[pc])

    def test_lunaris_kernel_modules(self):
        # 独立校验 Lunaris 内核模块（缺外部 vendor_dlkm.img 时显式跳过而非静默省略）。
        dlkm_img = ROOT / '.batchA-local/vendor_dlkm.img'
        if not dlkm_img.is_file():
            self.skipTest('缺少外部 Lunaris vendor_dlkm.img，跳过内核模块反汇编核验')
        tool = shutil.which('aarch64-linux-gnu-objdump') or 'objdump'
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            xiaomi, goodix = (tmp_dir / (name + '.ko') for name in ('xiaomi_touch', 'goodix_core'))
            for module in (xiaomi, goodix):
                module.write_bytes(subprocess.check_output(
                    ['debugfs', '-R', 'cat /lib/modules/' + module.name, dlkm_img],
                    stderr=subprocess.PIPE))
            checks = {
                xiaomi: {
                    0xd04: 'mov w2, #0x8', 0xd08: '__arch_copy_from_user', 0xd60: 'ldp w0, w1, [sp]',
                    0xd6c: 'ldr w20, [sp]', 0xeec: 'str w0, [sp, #4]', 0xe5c: 'mov w2, #0x8',
                    0xe60: '__arch_copy_to_user', 0x119c: 'queue_delayed_work_on', 0xb50: 'ldr w1, [x8, #96]',
                    0xb54: 'blr x21', 0x344: 'str w2, [x8, #100]', 0x350: 'sysfs_notify',
                    0x1218: 'casal w9, w2, [x0]', 0x1268: 'stlxr w10, w9, [x0]'},
                goodix: {
                    0x67ac: 'orr w8, w8, #0x2', 0x67bc: 'orr w8, w8, #0x1', 0x67d0: 'strb w8, [x0, #864]',
                    0x68a8: 'ubfx w0, w8, #1, #1', 0xf258: 'irq_set_irq_wake', 0xf468: 'cmp w3, #0xcc',
                    0xf474: 'tbnz w8, #1, f598', 0xf5b0: 'mov w0, #0x1', 0xf5d4: 'mov w1, #0x1',
                    0xf5fc: 'notify_oneshot_sensor'},
            }
            for file, sites in checks.items():
                asm = subprocess.check_output([tool, '-d', '-C', '-j', '.text', '--no-show-raw-insn', file], text=True)
                ops = {int(pc, 16): ' '.join(op.split()) for pc, op in re.findall(r'^\s*([0-9a-f]+):\s+(.+)$', asm, re.M)}
                for pc, instruction in sites.items():
                    with self.subTest(file=file.name, pc=hex(pc)):
                        self.assertIn(instruction, ops[pc])
                if file == goodix:
                    self.assertNotIn('input_event', ''.join(op for pc, op in ops.items() if 0xf468 <= pc <= 0xf5fc))

    def test_wake_key_and_honor_gesture_are_separate(self):
        self.assertRegex(read(IMAGE, 'system/usr/keylayout/Generic.kl'), rb'(?m)^key\s+143\s+WAKEUP[ \t]*$')
        config = read(IMAGE, 'product_h/etc/xml/hn_easywakeupmotion_config.xml')
        self.assertIn(b'name="Double_Touch" support="1" value="0" flag="0" keycode="131"', config)
        with ZipFile(BytesIO(read(IMAGE, 'system/framework/framework.jar'))) as jar:
            keys = jar.read('classes4.dex')
        # KeyEvent.isWakeKey(int) 跳表中 224 指向返回真的第 5 个代码单元。
        self.assertEqual(keys[0x38e640:0x38e64e], bytes.fromhex('2c01 0800 0000 1200 0f00 1210 0f00'))
        self.assertEqual(unpack_from('<2H16i', keys, 0x38e650),
                         (0x200, 8, 27, 82, 224, 225, 264, 265, 266, 267) + (5,) * 8)

    def test_three_real_bases_converge_and_preserve_callers(self):
        current = read_baseline(IMAGE, touch.PATH, 'r59_services-magic.jar')
        r58 = read_baseline(touch.pending.IMAGE, touch.PATH, 'r58_services-magic.jar')
        self.assertEqual(sha256(current).hexdigest(), touch.R59_SOURCE)
        self.assertEqual(sha256(r58).hexdigest(), touch.serial.TARGET)
        patched = touch.patch(current)
        self.assertEqual(patched, touch.patch(r58))
        self.assertEqual(patched, touch.patch(touch.pending.patch(r58)))
        self.assertEqual(sha256(patched).hexdigest(), touch.TARGET)
        with ZipFile(BytesIO(current)) as before, ZipFile(BytesIO(patched)) as after, TemporaryDirectory() as tmp:
            self.assertIsNone(after.testzip())
            self.assertEqual(before.namelist(), after.namelist())
            changed = [file for file in before.namelist() if before.read(file) != after.read(file)]
            self.assertEqual(changed, ['classes.dex'])
            disk = Path(tmp) / 'classes.dex'
            disk.write_bytes(before.read('classes.dex'))
            original = methods(disk)
            disk.write_bytes(after.read('classes.dex'))
            self.assertEqual(sha256(disk.read_bytes()).hexdigest(), touch.DEX_TARGET)
            subprocess.run(['dexdump', '-c', disk], check=True, capture_output=True)
            self.assertIn('com.hihonor.permission.EASY_WAKE_UP', original['.setEasyWakeUpFlag'])
            self.assertEqual(methods(disk), original)
            self.assertIn('MarbleTouch;.manual:', original['.setEasyWakeUpFlag'])
            self.assertIn('MarbleTouch;.apply:', original['.setGestureValue'])
            self.assertIn('MarbleTouch;.restore:', original['$1.onReceive'])
            self.assertIn('"wakeup_double_switch_state"', original['.saveTouchPointNodePath'])
            self.assertIn('"Double_Touch_Keycode"', original['.readDatabaseItems'])
            self.assertIn('008b: invoke-direct {v6, v7}', original['.handleWakeUpKey'])
            self.assertIn('.processSensorChange:()Z', original['.handleWakeUpKeyInternal'])
            self.assertIn('sDoubleTouchKeyCode:I', original['.getWakeupIndex'])
            self.assertIn('0004: const/4 v0, #int -1', original['.getWakeupIndex'])
            self.assertIn('00d7: const/16 v3, #int 15', original['.processEasyWakeUp'])
            self.assertIn('PowerManager;.wakeUp:(JILjava/lang/String;)V', original['.processEasyWakeUp'])
        for bad in (patched, current[:-1]):
            with self.assertRaises(ValueError):
                touch.patch(bad)
