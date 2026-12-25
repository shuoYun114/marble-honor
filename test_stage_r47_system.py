"""核对 BatteryService 充电类型来源和非目标字节。"""

from hashlib import sha256
from io import BytesIO
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import build_dsu
from preflight_r47 import check_payloads
from verify_dsu_r18 import verify_paths
from prepare_dsu_r18 import WORK
from stage_r47_system import PATH, TARGET, VIP_PATH, VIP_TARGET, patch_battery, stage_system


IMAGE = WORK / 'r46-compat-trial/system.img'


class BaselineTests(unittest.TestCase):
    def test_variants_keep_independent_pins(self):
        import r47_avatar as avatar
        import r47_sim as sim
        from stage_r47_system import system_plan
        plain, pins = system_plan('r47-touch')
        combined, sim_pins = system_plan('r47-sim')
        window, window_pins = system_plan('r47-window')
        self.assertEqual(len(plain), 3)
        self.assertEqual(len(combined), 7)
        self.assertEqual(combined, {**plain, **sim.TRANSFORMS})
        self.assertEqual(sim_pins, {**pins, **sim.TARGETS})
        self.assertEqual(window, {**combined, PATH: avatar.patch})
        self.assertEqual(window_pins, {**sim_pins, PATH: avatar.TARGET})
        self.assertEqual(sim_pins[PATH], TARGET)

    def test_touch_plan_does_not_change_original(self):
        import r47_doubletap as touch
        from stage_r47_system import system_plan
        combined, pins = system_plan('r47-touch')
        base, old_pins = system_plan()
        self.assertEqual(set(base), {PATH, VIP_PATH})
        self.assertEqual(old_pins, {PATH: TARGET, VIP_PATH: VIP_TARGET})
        self.assertEqual(combined, {**base, touch.PATH: touch.patch})
        self.assertEqual(pins, {**old_pins, touch.PATH: touch.TARGET})
        with self.assertRaisesRegex(ValueError, '未知'):
            system_plan('r47-unverified')

    def test_rejects_preflight_or_other_report(self):
        with TemporaryDirectory() as d:
            path = Path(d) / 'r46-compat-trial/system-verification.json'
            path.parent.mkdir()
            path.write_bytes(b'{"mounted_readback":false}')
            with patch('prepare_dsu_r18.WORK', Path(d)), self.assertRaisesRegex(ValueError, 'SHA-256'):
                build_dsu.r47_baseline()

    @unittest.skipUnless(IMAGE.is_file(), '需已交付的 r46-compat')
    def test_release_chain(self):
        images, verified, name = build_dsu.r47_baseline()
        self.assertEqual(images['system'], IMAGE)
        self.assertIn('-r46-compat-', name)
        self.assertIs(verified['system_a']['mounted_readback'], True)
        self.assertEqual(verified['system_a']['base_paths_verified'], 34035)
        self.assertEqual(verified['system_a']['sha256'],
                         '876afb7cbb703d1307ff482350b6b0c01150fffb6a5ad68ded486acf3fc7769f')
        with patch.object(build_dsu, 'R46_COMPAT_REPORT_SHA256', '0' * 64), \
                self.assertRaisesRegex(ValueError, 'published r46-compat'):
            build_dsu.r47_baseline()


@unittest.skipUnless(IMAGE.is_file() and shutil.which('dump.erofs') and shutil.which('dexdump'),
                     '需 r46-compat 实际镜像和 DEX 工具')
class BatteryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + PATH, IMAGE])
        cls.after = patch_battery(cls.before)
        with ZipFile(BytesIO(cls.after)) as jar:
            cls.dex = jar.read('classes.dex')
        with TemporaryDirectory() as tmp:
            dex = Path(tmp) / 'classes.dex'
            dex.write_bytes(cls.dex)
            subprocess.run(['dexdump', '-c', dex], check=True, capture_output=True)
            with subprocess.Popen(['dexdump', '-d', dex], stdout=subprocess.PIPE, text=True,
                                  errors='replace') as proc:
                body = []
                active = False
                for line in proc.stdout:
                    if '|[' in line:
                        active = 'com.android.server.BatteryService.isWirelessCharge:()Z' in line
                    elif active and '|' in line:
                        body.append(line.partition('|')[2].strip())
            if proc.returncode or not body:
                raise ValueError('无法读取无线充电判定方法')
            cls.body = '\n'.join(body)

    def test_no_private_node_read(self):
        self.assertNotIn('FileUtils;.readTextFile', self.body)
        self.assertNotIn('Ljava/io/File;', self.body)

    def test_health_info_and_null_result(self):
        self.assertIn('BatteryService;.mHealthInfo:Landroid/hardware/health/HealthInfo;', self.body)
        self.assertIn('HealthInfo;.chargerWirelessOnline:Z', self.body)
        self.assertIn('move-object v1, v3', self.body)
        self.assertIn('const/4 v3, #int 0', self.body)
        self.assertIn('iget-object v1, v1', self.body)
        self.assertIn('if-eqz v1, 0018', self.body)
        self.assertIn('iget-boolean v3, v1', self.body)
        self.assertIn('0018: return v3', self.body)

    def test_reject_drift_and_reapplication(self):
        for bad in (self.before[:-1], self.after):
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                patch_battery(bad)

    def test_archive(self):
        with TemporaryDirectory() as d:
            source, dest = Path(d) / 'source.tar', Path(d) / 'candidate.tar'
            with tarfile.open(source, 'w', format=tarfile.PAX_FORMAT) as archive:
                info = tarfile.TarInfo('./' + PATH)
                info.size = len(self.before)
                info.pax_headers = {'SCHILY.xattr.security.selinux': 'u:object_r:system_file:s0'}
                archive.addfile(info, BytesIO(self.before))
                library = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + VIP_PATH, IMAGE])
                vip = tarfile.TarInfo('./' + VIP_PATH)
                vip.size = len(library)
                vip.mode = 0o755
                vip.pax_headers = info.pax_headers.copy()
                archive.addfile(vip, BytesIO(library))
            with self.assertRaisesRegex(ValueError, '基线'):
                stage_system(source, source)
            stage_system(source, dest)
            if shutil.which('mkfs.erofs'):
                image = Path(d) / 'candidate.img'
                subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '-T1533657660',
                                '--quiet', image, dest], check=True)
                check_payloads(image)
            before, after = Path(d) / 'before', Path(d) / 'after'
            for folder, path in ((before, source), (after, dest)):
                with tarfile.open(path) as tar:
                    tar.extractall(folder, filter='data')
            for folder in [before, *before.rglob('*')]:
                if folder.is_dir():
                    shutil.copystat(folder, after / folder.relative_to(before))
            report = verify_paths('system', before, after, 'r47')
            self.assertEqual(report['payload_sha256'], {PATH: TARGET, VIP_PATH: VIP_TARGET})
            shutil.copy2(before / VIP_PATH, after / VIP_PATH)
            with self.assertRaisesRegex(ValueError, 'Unexpected system changes'):
                verify_paths('system', before, after, 'r47')
            with tarfile.open(dest) as archive:
                entries = archive.getmembers()
                self.assertEqual(len(entries), 2)
                for entry, original, digest in zip(entries, (info, vip), (TARGET, VIP_TARGET), strict=True):
                    self.assertEqual(entry.name, original.name)
                    self.assertEqual(entry.pax_headers, original.pax_headers)
                    self.assertEqual(entry.mode, original.mode)
                    self.assertEqual(sha256(archive.extractfile(entry).read()).hexdigest(), digest)

    def test_no_other_method_or_jar_change(self):
        with ZipFile(BytesIO(self.after)) as jar:
            self.assertIsNone(jar.testzip())
            central = jar.start_dir
        restored = bytearray(self.after)
        for pos, count in ((14, 4), (44 + 8, 24), (44 + 0x251a0c, 48), (central + 16, 4)):
            restored[pos:pos+count] = self.before[pos:pos+count]
        self.assertTrue(restored == self.before)
