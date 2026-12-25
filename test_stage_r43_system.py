"""r43 system 分区修复（com.hihonor.nfc.xml 共享库声明 + 快充显示桥接脚本）的单元测试。"""

from hashlib import sha256
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from stage_r40_system import REFRESH_SCRIPT_PATH, SYSTEM_LABEL, _add_tar_entry
import stage_r43_system as rs


class StageR43SystemTests(unittest.TestCase):
    def test_permission_xml_is_valid_library_declaration(self):
        root = ET.fromstring(rs.HONOR_NFC_PERM_XML)
        self.assertEqual(root.tag, 'permissions')
        libs = root.findall('library')
        self.assertEqual(len(libs), 1)
        self.assertEqual(libs[0].get('name'), 'com.hihonor.nfc')
        self.assertEqual(libs[0].get('file'), '/system/framework/com.hihonor.nfc.jar')

    def test_refresh_script_r43_shell_syntax_and_quick_charge_thresholds(self):
        res = subprocess.run(['sh', '-n'], input=rs.REFRESH_SYNC_SCRIPT_R43, capture_output=True)
        self.assertEqual(res.returncode, 0, res.stderr.decode('utf-8', 'replace'))

        script_text = rs.REFRESH_SYNC_SCRIPT_R43.decode('utf-8')
        func_start = script_text.index('detect_quick_charge() {')
        func_end = script_text.index('\nwhile true; do', func_start)
        func_body = script_text[func_start:func_end]

        cases = [
            ('  AC powered: false\n  USB powered: false\n  status: 3\n  Max charging current: 0\n  Max charging voltage: 0\n', '0'),
            ('  AC powered: false\n  USB powered: true\n  status: 2\n  Max charging current: 500000\n  Max charging voltage: 5000000\n', '0'),
            ('  AC powered: true\n  USB powered: false\n  status: 2\n  Max charging current: 2000000\n  Max charging voltage: 9000000\n', '2'),
            ('  AC powered: true\n  USB powered: false\n  status: 2\n  Max charging current: 6100000\n  Max charging voltage: 11000000\n', '3'),
            ('  AC powered: true\n  USB powered: false\n  status: 2\n  Max charging current: 3000000\n  Max charging voltage: 11000000\n', '3'),
        ]
        for mock_dump, expected in cases:
            harness = (
                f'dumpsys() {{ cat <<\'EOF\'\n{mock_dump}EOF\n}}\n'
                f'{func_body}\n'
                'detect_quick_charge\n'
            )
            out = subprocess.run(['sh', '-c', harness], check=True, capture_output=True, text=True).stdout.strip()
            self.assertEqual(out, expected, f'Failed for mock dump:\n{mock_dump}')

    def test_patch_refresh_script_r43_validates_baseline_hash(self):
        sample = b'#!/system/bin/sh\necho r40\n'
        with patch.object(rs, 'R40_REFRESH_SCRIPT_SHA256', sha256(sample).hexdigest()):
            patched = rs.patch_refresh_script_r43(sample)
        self.assertEqual(patched, rs.REFRESH_SYNC_SCRIPT_R43)
        self.assertIn(b'hihonor.intent.action.BATTERY_QUICK_CHARGE', patched)
        self.assertIn(b'quick_charge_status', patched)
        with self.assertRaises(ValueError):
            rs.patch_refresh_script_r43(b'wrong')

    def test_stage_system_updates_script_and_adds_permission_xml(self):
        stub_script = b'#!/system/bin/sh\necho old\n'
        with TemporaryDirectory() as td:
            src = Path(td) / 'r42.tar'
            dst = Path(td) / 'r43.tar'
            with tarfile.open(src, 'w', format=tarfile.PAX_FORMAT) as arc:
                _add_tar_entry(arc, rs.HONOR_NFC_JAR_PATH, b'jar', 0o644, 0)
                _add_tar_entry(arc, REFRESH_SCRIPT_PATH, stub_script, 0o755, 2000)
            with patch.object(rs, 'R40_REFRESH_SCRIPT_SHA256', sha256(stub_script).hexdigest()):
                rs.stage_system(src, dst)
            with tarfile.open(dst, 'r') as out:
                by_name = {m.name.removeprefix('./'): m for m in out}
                self.assertIn(rs.HONOR_NFC_PERM_PATH, by_name)
                m_xml = by_name[rs.HONOR_NFC_PERM_PATH]
                self.assertEqual((m_xml.mode, m_xml.uid, m_xml.gid), (0o644, 0, 0))
                self.assertEqual(m_xml.pax_headers.get('SCHILY.xattr.security.selinux'), SYSTEM_LABEL)
                self.assertEqual(out.extractfile(m_xml).read(), rs.HONOR_NFC_PERM_XML)

                m_sh = by_name[REFRESH_SCRIPT_PATH]
                self.assertEqual((m_sh.mode, m_sh.uid, m_sh.gid), (0o755, 0, 2000))
                self.assertEqual(m_sh.pax_headers.get('SCHILY.xattr.security.selinux'), SYSTEM_LABEL)
                self.assertEqual(out.extractfile(m_sh).read(), rs.REFRESH_SYNC_SCRIPT_R43)

    def test_stage_system_rejects_missing_jar_or_duplicate_xml(self):
        stub_script = b'#!/system/bin/sh\n'
        with TemporaryDirectory() as td:
            no_jar = Path(td) / 'no_jar.tar'
            with tarfile.open(no_jar, 'w', format=tarfile.PAX_FORMAT) as arc:
                _add_tar_entry(arc, REFRESH_SCRIPT_PATH, stub_script, 0o755, 2000)
            with patch.object(rs, 'R40_REFRESH_SCRIPT_SHA256', sha256(stub_script).hexdigest()):
                with self.assertRaises(ValueError):
                    rs.stage_system(no_jar, Path(td) / 'out1.tar')

            dup = Path(td) / 'dup.tar'
            with tarfile.open(dup, 'w', format=tarfile.PAX_FORMAT) as arc:
                _add_tar_entry(arc, rs.HONOR_NFC_JAR_PATH, b'jar', 0o644, 0)
                _add_tar_entry(arc, REFRESH_SCRIPT_PATH, stub_script, 0o755, 2000)
                _add_tar_entry(arc, rs.HONOR_NFC_PERM_PATH, b'dup', 0o644, 0)
            with patch.object(rs, 'R40_REFRESH_SCRIPT_SHA256', sha256(stub_script).hexdigest()):
                with self.assertRaises(ValueError):
                    rs.stage_system(dup, Path(td) / 'out2.tar')


if __name__ == '__main__':
    unittest.main()
