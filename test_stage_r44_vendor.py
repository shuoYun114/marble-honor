"""r44 vendor 分区修复单元测试：杜比开关激活、8 项标准传感器特征声明与 tar 打包校验。"""

from hashlib import sha256
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import stage_r44_vendor as rv


def _sample_vendor_prop() -> bytes:
    return (
        b'# block 1\n'
        b'vendor.audio.dolby.ds2.enabled=false\n'
        b'vendor.audio.dolby.ds2.hardbypass=false\n'
        b'ro.vendor.audio.dolby.dax.support=true\n'
        b'# block 2\n'
        b'vendor.audio.dolby.ds2.enabled=false\n'
        b'vendor.audio.dolby.ds2.hardbypass=false\n'
    )


class StageR44VendorTest(unittest.TestCase):
    def test_patch_vendor_prop_enables_both_dolby_ds2_flags(self):
        raw = _sample_vendor_prop()
        expected = raw.replace(
            b'vendor.audio.dolby.ds2.enabled=false\n',
            b'vendor.audio.dolby.ds2.enabled=true\n',
        )
        with patch.object(rv, 'PROP_R40_SHA256', sha256(raw).hexdigest()), \
             patch.object(rv, 'PROP_PATCHED_SHA256', sha256(expected).hexdigest()):
            out = rv.patch_vendor_prop_r44(raw)
        self.assertEqual(out.count(b'vendor.audio.dolby.ds2.enabled=true\n'), 2)
        self.assertEqual(out.count(b'vendor.audio.dolby.ds2.enabled=false\n'), 0)
        self.assertEqual(out.count(b'vendor.audio.dolby.ds2.hardbypass=false\n'), 2)

    def test_patch_vendor_prop_rejects_wrong_hash_or_missing_duplicate(self):
        with self.assertRaises(ValueError):
            rv.patch_vendor_prop_r44(b'vendor.audio.dolby.ds2.enabled=false\n')

    def test_sensor_permission_xmls_cover_exact_eight_marble_sensors(self):
        self.assertEqual(len(rv.SENSOR_PERM_FILES), 8)
        self.assertNotIn('etc/permissions/android.hardware.sensor.barometer.xml', rv.SENSOR_PERM_FILES)
        for name in rv.SENSOR_FEATURES:
            path = f'etc/permissions/android.hardware.sensor.{name}.xml'
            self.assertIn(path, rv.SENSOR_PERM_FILES)
            root = ET.fromstring(rv.SENSOR_PERM_FILES[path])
            self.assertEqual(root.tag, 'permissions')
            self.assertEqual(len(root), 1)
            self.assertEqual(root[0].attrib, {'name': f'android.hardware.sensor.{name}'})
            self.assertEqual(rv.ADDED_FILES[path], (0o644, 0, rv.VENDOR_CONFIGS_LABEL))

    def test_stage_vendor_updates_prop_and_appends_sensor_xmls_with_xattr(self):
        raw = _sample_vendor_prop()
        expected = raw.replace(
            b'vendor.audio.dolby.ds2.enabled=false\n',
            b'vendor.audio.dolby.ds2.enabled=true\n',
        )
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_tar = root / 'before.tar'
            dst_tar = root / 'after.tar'
            with tarfile.open(src_tar, 'w', format=tarfile.PAX_FORMAT) as arc:
                info = tarfile.TarInfo(name='./build.prop')
                info.size = len(raw)
                info.mode = 0o600
                info.pax_headers = {'SCHILY.xattr.security.selinux': rv.VENDOR_FILE_LABEL}
                from io import BytesIO
                arc.addfile(info, BytesIO(raw))

            with patch.object(rv, 'PROP_R40_SHA256', sha256(raw).hexdigest()), \
                 patch.object(rv, 'PROP_PATCHED_SHA256', sha256(expected).hexdigest()):
                rv.stage_vendor(src_tar, dst_tar)

            with tarfile.open(dst_tar, 'r') as arc:
                members = {m.name.removeprefix('./'): m for m in arc.getmembers()}
                self.assertEqual(len(members), 9)
                self.assertEqual(arc.extractfile(members['build.prop']).read(), expected)
                for path, payload in rv.SENSOR_PERM_FILES.items():
                    m = members[path]
                    self.assertEqual(m.mode, 0o644)
                    self.assertEqual((m.uid, m.gid), (0, 0))
                    self.assertEqual(m.pax_headers.get('SCHILY.xattr.security.selinux'), rv.VENDOR_CONFIGS_LABEL)
                    self.assertEqual(arc.extractfile(m).read(), payload)


if __name__ == '__main__':
    unittest.main()
