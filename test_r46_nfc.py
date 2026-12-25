"""r46 NFC：用 r45 实际镜像复现属性覆盖和进入私有 AIDL 等待的分支。"""

from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from r46_nfc import PATCHES


PROP = 'product_h/def/default/prop/local.prop'
JNI = 'system/lib64/libnfc_nci_jni.so'
IMAGE = Path(__file__).parent / 'work/dsu/r45/system.img'


class NfcTests(unittest.TestCase):
    def test_only_two_system_files(self):
        self.assertEqual(set(PATCHES), {PROP, JNI})

    def test_reject_wrong_source(self):
        for name, (_, _, transform) in PATCHES.items():
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'SHA-256'):
                transform(b'msc.config.nfc_on=false\n')

    def test_reject_wrong_target(self):
        data = b'msc.config.nfc_on=false\n'
        transform = PATCHES[PROP][2]
        with patch.dict(PATCHES, {PROP: (sha256(data).hexdigest(), '0' * 64, transform)}):
            with self.assertRaisesRegex(ValueError, 'r46 .*SHA-256'):
                transform(data)


@unittest.skipUnless(IMAGE.is_file() and shutil.which('dump.erofs'), '需 r45 镜像和 dump.erofs')
class NfcImageTests(unittest.TestCase):
    def test_apk_links_to_system_jni(self):
        link = '/system/app/NfcNci_45/lib/arm64/libnfc_nci_jni.so'
        target = subprocess.check_output(['dump.erofs', '--cat', f'--path={link}', IMAGE])
        self.assertEqual(target, f'/{JNI}'.encode())

    def apply(self, path):
        old_sha, new_sha, transform = PATCHES[path]
        old = subprocess.check_output(['dump.erofs', '--cat', f'--path=/{path}', IMAGE])
        self.assertEqual(sha256(old).hexdigest(), old_sha)
        return old, transform(old), new_sha

    def test_default_no_longer_overrides_enable(self):
        old, new, expected = self.apply(PROP)
        self.assertIn(b'msc.config.nfc_on=true', new.splitlines())
        self.assertEqual(new, old.replace(b'msc.config.nfc_on=false\n', b'msc.config.nfc_on=true\n'))
        self.assertEqual(sha256(new).hexdigest(), expected)

    def test_missing_honor_hidl_returns_before_aidl_wait(self):
        old, new, expected = self.apply(JNI)
        pc = 0x2631A0

        def cbz_x8_target(image):
            instruction = int.from_bytes(image[pc:pc + 4], 'little')
            self.assertEqual(instruction & 0xFF00001F, 0xB4000008)
            return pc + ((instruction >> 5) & 0x7FFFF) * 4

        self.assertEqual(cbz_x8_target(old), 0x263220)
        self.assertEqual(cbz_x8_target(new), 0x2632E4)
        self.assertEqual(new[:pc], old[:pc])
        self.assertEqual(new[pc + 4:], old[pc + 4:])
        self.assertEqual(sha256(new).hexdigest(), expected)

    @unittest.skipUnless(shutil.which('aarch64-linux-gnu-objdump'), '需要 AArch64 反汇编工具')
    def test_hal_lifecycle(self):
        # 校验实际执行目标：标准 INfc 仍可连接，缺少两个私有接口时打开和关闭均可返回。
        _, updated, _ = self.apply(JNI)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'libnfc_nci_jni.so'
            path.write_bytes(updated)
            dump = subprocess.check_output([
                'aarch64-linux-gnu-objdump', '-Cd', '--start-address=0x249b20',
                '--stop-address=0x2690ec', path,
            ], text=True)
        insns = {}
        for line in dump.splitlines():
            address, _, op = line.partition(':')
            if address.strip().isalnum() and op.strip():
                insns[address.strip()] = ' '.join(op.split()[1:])
        self.assertIn('honor::ext::initHnHal()', insns['249b2c'])
        self.assertIn('cbz x8, 2632e4', insns['2631a0'])
        self.assertEqual(insns['263308'], 'ret')
        self.assertIn('AServiceManager_waitForService', insns['251314'])
        self.assertIn('aidl::android::hardware::nfc::INfc::fromBinder', insns['251324'])
        self.assertIn('honor::IsGdx()', insns['26909c'])
        self.assertIn('tbz w0, #0, 2690c0', insns['2690a0'])
        self.assertIn('AServiceManager_checkService', insns['268770'])
        self.assertIn('cbz x8, 2634e0', insns['2633e0'])
        self.assertIn('cbz x8, 263578', insns['2634f8'])
        self.assertIn('b 2634b4', insns['2635f0'])
        self.assertEqual(insns['2634dc'], 'ret')
        self.assertIn('cbz x0, 263770', insns['2636fc'])
        self.assertIn('cbz x0, 2637a4', insns['263778'])
        self.assertEqual(insns['2637c8'], 'ret')


if __name__ == '__main__':
    unittest.main()
