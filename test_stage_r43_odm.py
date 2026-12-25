"""r43 ODM 分区修复（清理 ColorOS 报错权限 XML + 禁用 5 个 oplus 残留服务）的单元测试。"""

from hashlib import sha256
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import stage_r43_odm as ro


class StageR43OdmTests(unittest.TestCase):
    def test_patch_oplus_nfc_grant_xml_replaces_packages_with_empty_permissions(self):
        sample = b'<?xml version="1.0" encoding="utf-8"?>\n<packages><default-grant-permissions package="com.android.nfc"/></packages>\n'
        with patch.dict(ro.BASELINE_SHA256, {ro.OPLUS_NFC_GRANT_PATH: sha256(sample).hexdigest()}):
            patched = ro.patch_oplus_nfc_grant_xml(sample)
        root = ET.fromstring(patched)
        self.assertEqual(root.tag, 'permissions')
        self.assertEqual(len(root), 0)

    def test_patch_oplus_nfc_grant_xml_rejects_wrong_hash_or_root(self):
        with self.assertRaises(ValueError):
            ro.patch_oplus_nfc_grant_xml(b'<packages/>')
        bad = b'<permissions/>'
        with patch.dict(ro.BASELINE_SHA256, {ro.OPLUS_NFC_GRANT_PATH: sha256(bad).hexdigest()}):
            with self.assertRaises(ValueError):
                ro.patch_oplus_nfc_grant_xml(bad)

    def test_patch_oplus_charger_rc_disables_service_and_comments_triggers(self):
        sample = (
            b'service oplus_charger_hal_service /odm/bin/hw/vendor.oplus.hardware.charger-V6-service\n'
            b'    class hal\n'
            b'    user system\n'
            b'\n'
            b'on boot\n'
            b'    chmod 0660 /dev/wls_dev\n'
            b'\n'
            b'on property:sys.boot_completed=1\n'
            b'    chmod 0666 /sys/class/qcom-battery/charge_control_limit\n'
        )
        with patch.dict(ro.BASELINE_SHA256, {ro.OPLUS_CHARGER_RC_PATH: sha256(sample).hexdigest()}):
            patched = ro.patch_oplus_charger_rc(sample)
        self.assertIn(b'    disabled\n', patched)
        self.assertIn(b'# on boot\n', patched)
        self.assertIn(b'#     chmod 0666 /sys/class/qcom-battery/charge_control_limit\n', patched)
        for line in patched.splitlines():
            self.assertFalse(line.startswith(b'on '))

    def test_patch_oplus_perf_rc_appends_disabled_and_rejects_already_disabled(self):
        sample = (
            b'service oplus.performance.hal.service-1-0 /odm/bin/hw/vendor-oplus-hardware-performance-V1-service\n'
            b'    class hal\n'
            b'    user root\n'
        )
        with patch.dict(ro.BASELINE_SHA256, {ro.OPLUS_PERF_RC_PATH: sha256(sample).hexdigest()}):
            patched = ro.patch_oplus_perf_rc(sample)
        self.assertTrue(patched.endswith(b'    disabled\n'))

        already = sample + b'    disabled\n'
        with patch.dict(ro.BASELINE_SHA256, {ro.OPLUS_PERF_RC_PATH: sha256(already).hexdigest()}):
            with self.assertRaises(ValueError):
                ro.patch_oplus_perf_rc(already)

    def test_expected_hashes_are_real_sha256(self):
        self.assertEqual(set(ro.EXPECTED_MODIFIED_SHA256), set(ro.TRANSFORMS))
        for path, digest in ro.EXPECTED_MODIFIED_SHA256.items():
            self.assertEqual(len(digest), 64, f'Invalid digest for {path}: {digest}')
            int(digest, 16)


if __name__ == '__main__':
    unittest.main()
