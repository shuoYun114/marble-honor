"""r46 真文件归档、EROFS 抽检和 marble 底层兼容性。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_dsu
from prepare_dsu_r18 import WORK
import stage_r46_system as stage
from verify_dsu_r18 import verify_paths


R45 = WORK / 'r45'
KEEP = 'product_h/etc/xml/lcd/DualSensorConfig.xml'


def read_file(image, path):
    return subprocess.check_output(['dump.erofs', '--cat', f'--path=/{path}', image])


class StageTests(unittest.TestCase):
    def test_scope(self):
        self.assertEqual(set(stage.TRANSFORMS), {
            'system/framework/services.jar', 'system/framework/services-magic.jar',
            'system/lib64/libnfc_nci_jni.so', 'product_h/def/default/prop/local.prop',
            'system/bin/marble_refresh_sync.sh',
            'product_h/etc/xml/power_profile.xml',
        })
        for path, transform in stage.TRANSFORMS.items():
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'SHA-256'):
                transform(b'unknown')

    def test_missing_payload_does_not_replace_output(self):
        with TemporaryDirectory() as d:
            source, output = Path(d) / 'before.tar', Path(d) / 'after.tar'
            with tarfile.open(source, 'w'):
                pass
            output.write_bytes(b'prior')
            with self.assertRaisesRegex(ValueError, 'Missing TAR entry'):
                stage.stage_system(source, output)
            self.assertEqual(output.read_bytes(), b'prior')

    @unittest.skipUnless((R45 / 'system.img').is_file() and all(map(shutil.which, (
        'mkfs.erofs', 'dump.erofs', 'fsck.erofs'))), '需 r45 系统镜像和 erofs-utils')
    def test_real_payloads_round_trip(self):
        with TemporaryDirectory() as d:
            source, output, image = (Path(d) / p for p in ('before.tar', 'after.tar', 'test.img'))
            with tarfile.open(source, 'w', format=tarfile.PAX_FORMAT) as archive:
                for path in (*stage.PATCHES, KEEP):
                    data = read_file(R45 / 'system.img', path)
                    entry = tarfile.TarInfo('./' + path)
                    entry.size = len(data)
                    entry.mtime = 1533657660
                    entry.mode = 0o755 if path.endswith('.sh') else 0o644
                    entry.pax_headers = {'SCHILY.xattr.security.selinux': 'u:object_r:system_file:s0'}
                    archive.addfile(entry, BytesIO(data))
            stage.stage_system(source, output)
            with tarfile.open(source) as before, tarfile.open(output) as after:
                self.assertEqual(before.getnames(), after.getnames())
                for a, b in zip(before, after, strict=True):
                    self.assertEqual((a.mode, a.mtime, a.pax_headers), (b.mode, b.mtime, b.pax_headers))
            subprocess.run(['mkfs.erofs', '--quiet', '--tar=f', '-zlz4hc,9', '-C4096',
                            '-T1533657660', image, output], check=True)
            subprocess.run(['fsck.erofs', '--extract', image], check=True)
            stage.check_payloads(image)
            self.assertEqual(read_file(image, KEEP), read_file(R45 / 'system.img', KEEP))

            # 仅在临时目录验证与挂载回读相同的比对逻辑，不生成发布报告。
            old, new = Path(d) / 'old', Path(d) / 'new'
            for folder, archive in ((old, source), (new, output)):
                with tarfile.open(archive) as tar:
                    tar.extractall(folder, filter='data')
            for folder in [old, *old.rglob('*')]:
                if folder.is_dir():
                    shutil.copystat(folder, new / folder.relative_to(old))
            report = verify_paths('system', old, new, 'r46')
            self.assertEqual(report['modified_paths'], sorted(stage.PATCHES))
            self.assertEqual(report['payload_sha256'], stage.EXPECTED_MODIFIED_SHA256)
            (new / 'system/bin/marble_refresh_sync.sh').chmod(0o600)
            with self.assertRaisesRegex(ValueError, 'Metadata changed'):
                verify_paths('system', old, new, 'r46')
            (new / KEEP).write_bytes(b'drift')
            with self.assertRaisesRegex(ValueError, 'Unexpected system changes'):
                verify_paths('system', old, new, 'r46')

    def test_package_requires_exact_readback(self):
        baseline = {'bytes': 4096, 'sha256': 'a' * 64}
        report = dict(release='r46', baseline=baseline, added_paths=[],
                      modified_paths=sorted(stage.PATCHES), payload_sha256=stage.EXPECTED_MODIFIED_SHA256)

        def inputs():
            return {'vendor': R45 / 'vendor.img'}, {'system_a': baseline}, 'r45.zip'

        with patch.object(build_dsu, 'r46_baseline', side_effect=inputs), \
                patch('inspect_dsu_inputs.load_json', return_value=report) as read:
            images, verified, name = build_dsu.r46_inputs()
            self.assertEqual(images['vendor'], R45 / 'vendor.img')
            self.assertEqual(images['system'], WORK / 'r46/system.img')
            self.assertEqual(verified['system_a'], report)
            self.assertIn('r46-', name)
            for drift in ({'release': 'r45'}, {'baseline': {}}, {'modified_paths': []},
                          {'added_paths': ['extra']}, {'removed_paths': [KEEP]},
                          {'payload_sha256': {}}):
                read.return_value = {**report, **drift}
                with self.subTest(drift=drift), self.assertRaisesRegex(ValueError, 'r46 system'):
                    build_dsu.r46_inputs()

    @unittest.skipUnless((R45 / 'vendor.img').is_file() and shutil.which('dump.erofs'), '需 r45 vendor')
    def test_marble_hal_baseline(self):
        vendor = R45 / 'vendor.img'
        odm = WORK / 'r43/odm.img'
        names = subprocess.check_output(['dump.erofs', '--ls', '--path=/bin/hw', odm], text=True)
        nfc, = [line.split()[-1] for line in names.splitlines()
                if 'nfc' in line.lower() and 'oplus' not in line.lower()]
        rc_path = 'etc/init/' + nfc + '.rc'
        self.assertIn(b'service nqnfc_1_2_hal_service ', read_file(odm, rc_path))
        odm_pins = {
            'bin/hw/' + nfc: '80742130c2a82b21fb0f8888889880e8d3bbe8fc4928bf4b32b3fb126ef50570',
            rc_path: '000ff26980e30f70337979b04591cfdadc2049818026470ca4c1d791410bf2d1',
            'lib64/nfc_nci.nqx.default.hw.so': '9839d1df7291636f22e67257687b51f809df262f6c8ee53070aa4a8c8f8bfc9e',
        }
        pins = {
            'etc/libnfc-nci.conf': '4a9a17e1903acced2846ce80a350e8d2fa0d55f93aff1f5c36e0032b3be4b5a2',
            'bin/hw/android.hardware.power-service': '2e4af3eb99bdac6c740ce8b8c0997e095dee470d6f9382255ae191581efecef8',
            'bin/hw/vendor.qti.hardware.lights.service': '51a430f8afaa9b97b28772ae8fb71256dcde3381f6810c151de15ca518e6cc9c',
        }
        for candidate, expected in ((vendor, pins), (odm, odm_pins)):
            base = WORK.parent / 'base' / candidate.name
            for image in ([candidate, base] if base.is_file() else [candidate]):
                for path, pin in expected.items():
                    with self.subTest(image=image, path=path):
                        self.assertEqual(sha256(read_file(image, path)).hexdigest(), pin)
