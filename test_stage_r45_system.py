"""验证 r45 系统分区的字节补丁、AI 清单迁址和归档写入。"""

from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import stage_r44_system as r44
import stage_r45_system as r45


_LOCAL_PROP_R44 = (
    '# 显示与设备配置\n'
    'ro.sf.lcd_density=375\n'
    'ro.sf.real_lcd_density=375\n'
    'msc.config.notch_size=56,94,512,28\n'
    'ro.config.sysui.keyguard_support_transparent_mode=0\n'
    'ro.config.cpu_info_display=骁龙®8至尊版移动平台\n'
    'msc.config.comm_mgmt_chip=HONOR C1+\n'
    'msc.config.power_management_chip=HONOR E2\n'
    'msc.config.nfc_def_route=1\n'
    'persist.example.keep=unchanged\n'
).encode('utf-8')
_LOCAL_PROP_R45 = (
    '# 显示与设备配置\n'
    'ro.sf.lcd_density=459\n'
    'ro.sf.real_lcd_density=459\n'
    'msc.config.notch_size=56,82,512,16\n'
    'ro.config.cpu_info_display=第二代骁龙®7+ 移动平台\n'
    'msc.config.nfc_def_route=1\n'
    'nfc.node=/dev/nq-nci\n'
    'msc.config.nfc_on=true\n'
    'persist.example.keep=unchanged\n'
).encode('utf-8')

_DUAL_SENSOR_R44 = (
    b'<?xml version="1.0"?>\r\n'
    b'<DualSensorConfig>\r\n'
    b'    <HwNormalizedAutomaticBrightnessController>2</HwNormalizedAutomaticBrightnessController>\r\n'
    b'    <HwNormalizedManualBrightnessController>2</HwNormalizedManualBrightnessController>\r\n'
    b'    <Unchanged>2</Unchanged>\r\n'
    b'</DualSensorConfig>\r\n'
)
_DUAL_SENSOR_R45 = (
    b'<?xml version="1.0"?>\r\n'
    b'<DualSensorConfig>\r\n'
    b'    <HwNormalizedAutomaticBrightnessController>-1</HwNormalizedAutomaticBrightnessController>\r\n'
    b'    <HwNormalizedManualBrightnessController>-1</HwNormalizedManualBrightnessController>\r\n'
    b'    <Unchanged>2</Unchanged>\r\n'
    b'</DualSensorConfig>\r\n'
)

_REFRESH_START = b'#!/system/bin/sh\n\nsleep 2\n\n'
_REFRESH_LOOP = (
    b'detect_quick_charge() {\n'
    b'    printf "%s\\n" 1\n'
    b'}\n\n'
    b'TICK=0\n'
    b'LAST_CHARGE=0\n'
    b'while true; do\n'
)
_REFRESH_END = b'    TICK=$((TICK + 1))\n    sleep 1\ndone\n'
_REFRESH_CHARGE_R44 = (
    '    # 每 2 秒轮询一次充电状态，仅在快充档位变化时发送荣耀原生广播（低功耗零刷屏）\n'
    '    if [ $((TICK % 2)) -eq 0 ]; then\n'
    '        CUR_CHARGE=$(detect_quick_charge)\n'
    '        if [ -n "$CUR_CHARGE" ] && [ "$CUR_CHARGE" != "$LAST_CHARGE" ]; then\n'
    '            LAST_CHARGE="$CUR_CHARGE"\n'
    '            am broadcast --user all -a hihonor.intent.action.BATTERY_QUICK_CHARGE -f 0x60000000 '
    '--es quick_charge_status "$CUR_CHARGE" >/dev/null 2>&1\n'
    '        fi\n'
    '    fi\n'
).encode('utf-8')
_REFRESH_R44 = _REFRESH_START + _REFRESH_LOOP + _REFRESH_CHARGE_R44 + _REFRESH_END
_REFRESH_DEFAULTS_R45 = (
    '# r45 首次启动默认放行仅充电模式下 USB 调试与 YOYO 语音主开关（仅初始化一次，不覆盖用户手动设置）\n'
    'if [ "$(getprop persist.sys.marble.r45_defaults_seeded 2>/dev/null)" != "1" ]; then\n'
    '    settings put global allow_charging_adb 1 >/dev/null 2>&1\n'
    '    setprop persist.sys.magicvoice.ai_voice_control_feature_main_switch 1 >/dev/null 2>&1\n'
    '    setprop persist.sys.marble.r45_defaults_seeded 1 >/dev/null 2>&1\n'
    'fi\n\n'
).encode('utf-8')
_REFRESH_CHARGE_R45 = (
    '    # 每 2 秒轮询一次充电状态；档位变化立即广播，快充期间每 6 秒保活重发防止被 HwBatteryService 重置冲掉\n'
    '    if [ $((TICK % 2)) -eq 0 ]; then\n'
    '        CUR_CHARGE=$(detect_quick_charge)\n'
    '        if [ -n "$CUR_CHARGE" ]; then\n'
    '            if [ "$CUR_CHARGE" != "$LAST_CHARGE" ]; then\n'
    '                LAST_CHARGE="$CUR_CHARGE"\n'
    '                am broadcast --user all -a hihonor.intent.action.BATTERY_QUICK_CHARGE -f 0x60000000 '
    '--es quick_charge_status "$CUR_CHARGE" >/dev/null 2>&1\n'
    '            elif [ "$CUR_CHARGE" != "0" ] && [ $((TICK % 6)) -eq 0 ]; then\n'
    '                am broadcast --user all -a hihonor.intent.action.BATTERY_QUICK_CHARGE -f 0x60000000 '
    '--es quick_charge_status "$CUR_CHARGE" >/dev/null 2>&1\n'
    '            fi\n'
    '        fi\n'
    '    fi\n'
).encode('utf-8')
_REFRESH_R45 = (
    _REFRESH_START + _REFRESH_DEFAULTS_R45 + _REFRESH_LOOP + _REFRESH_CHARGE_R45 + _REFRESH_END
)


class StageR45SystemPatchTest(unittest.TestCase):
    def test_patch_local_prop_updates_all_eight_entries(self):
        with patch.object(r45, 'LOCAL_PROP_R44_SHA256', sha256(_LOCAL_PROP_R44).hexdigest()), \
             patch.object(r45, 'LOCAL_PROP_R45_SHA256', sha256(_LOCAL_PROP_R45).hexdigest()):
            out = r45.patch_local_prop_r45(_LOCAL_PROP_R44)
        self.assertEqual(out, _LOCAL_PROP_R45)

    def test_patch_local_prop_rejects_missing_or_duplicate_keys(self):
        entries = _LOCAL_PROP_R44.splitlines(keepends=True)[1:-1]
        self.assertEqual(len(entries), 8)
        for entry in entries:
            for count in (0, 2):
                with self.subTest(key=entry.split(b'=')[0].decode('ascii'), count=count):
                    raw = _LOCAL_PROP_R44.replace(entry, entry * count, 1)
                    with patch.object(r45, 'LOCAL_PROP_R44_SHA256', sha256(raw).hexdigest()):
                        with self.assertRaisesRegex(ValueError, rf'local\.prop entry expected once, got {count}$'):
                            r45.patch_local_prop_r45(raw)

    def test_patch_local_prop_rejects_existing_nfc_properties(self):
        for entry in (b'nfc.node=/dev/other\n', b'msc.config.nfc_on=false\n'):
            with self.subTest(entry=entry):
                raw = _LOCAL_PROP_R44 + entry
                with patch.object(r45, 'LOCAL_PROP_R44_SHA256', sha256(raw).hexdigest()):
                    with self.assertRaisesRegex(ValueError, 'unexpectedly contains NFC enable properties'):
                        r45.patch_local_prop_r45(raw)

    def test_patch_dual_sensor_updates_both_controllers_and_preserves_crlf(self):
        with patch.object(r45, 'DUAL_SENSOR_R44_SHA256', sha256(_DUAL_SENSOR_R44).hexdigest()), \
             patch.object(r45, 'DUAL_SENSOR_R45_SHA256', sha256(_DUAL_SENSOR_R45).hexdigest()):
            out = r45.patch_dual_sensor_r45(_DUAL_SENSOR_R44)
        self.assertEqual(out, _DUAL_SENSOR_R45)
        self.assertEqual(out.count(b'\r\n'), _DUAL_SENSOR_R44.count(b'\r\n'))
        self.assertNotRegex(out, rb'(?<!\r)\n|\r(?!\n)')

    def test_patch_dual_sensor_rejects_non_crlf_controller_lines(self):
        for ending in (b'\n', b'\r'):
            with self.subTest(ending=ending):
                raw = _DUAL_SENSOR_R44.replace(b'\r\n', ending)
                with patch.object(r45, 'DUAL_SENSOR_R44_SHA256', sha256(raw).hexdigest()):
                    with self.assertRaisesRegex(ValueError, r'DualSensorConfig\.xml entry expected once, got 0$'):
                        r45.patch_dual_sensor_r45(raw)

    def test_patch_refresh_sync_seeds_defaults_and_adds_six_second_keepalive(self):
        with patch.object(r45, 'REFRESH_SCRIPT_R44_SHA256', sha256(_REFRESH_R44).hexdigest()), \
             patch.object(r45, 'REFRESH_SCRIPT_R45_SHA256', sha256(_REFRESH_R45).hexdigest()):
            out = r45.patch_refresh_sync_r45(_REFRESH_R44)
        checked = subprocess.run(['sh', '-n'], input=out, capture_output=True, timeout=5)
        self.assertEqual(checked.returncode, 0, checked.stderr.decode('utf-8', errors='replace'))
        self.assertEqual(out, _REFRESH_R45)

    def test_patch_refresh_sync_rejects_missing_or_duplicate_initialization_anchor(self):
        anchor = b'sleep 2\n\ndetect_quick_charge()'
        cases = {
            '缺失': _REFRESH_R44.replace(anchor, b'sleep 3\n\ndetect_quick_charge()', 1),
            '重复': _REFRESH_R44 + b'\n' + anchor + b' { :; }\n',
        }
        for case, raw in cases.items():
            with self.subTest(case=case):
                with patch.object(r45, 'REFRESH_SCRIPT_R44_SHA256', sha256(raw).hexdigest()):
                    with self.assertRaisesRegex(ValueError, 'Refresh script initialization anchor expected once'):
                        r45.patch_refresh_sync_r45(raw)

    def test_patch_refresh_sync_rejects_missing_or_duplicate_charge_block(self):
        for count in (0, 2):
            with self.subTest(count=count):
                raw = _REFRESH_R44.replace(_REFRESH_CHARGE_R44, _REFRESH_CHARGE_R44 * count, 1)
                with patch.object(r45, 'REFRESH_SCRIPT_R44_SHA256', sha256(raw).hexdigest()):
                    with self.assertRaisesRegex(ValueError, rf'Refresh script charge block expected once, got {count}$'):
                        r45.patch_refresh_sync_r45(raw)

    def test_patches_reject_wrong_source_hash(self):
        cases = (
            (r45.patch_local_prop_r45, _LOCAL_PROP_R44, 'local.prop'),
            (r45.patch_dual_sensor_r45, _DUAL_SENSOR_R44, 'DualSensorConfig.xml'),
            (r45.patch_refresh_sync_r45, _REFRESH_R44, 'marble_refresh_sync.sh'),
        )
        for transform, raw, filename in cases:
            with self.subTest(filename=filename):
                message = rf'^{re.escape(filename)} SHA-256 [0-9a-f]{{64}} does not match pin [0-9a-f]{{64}}$'
                with self.assertRaisesRegex(ValueError, message):
                    transform(raw)

    def test_patches_reject_wrong_output_hash(self):
        cases = (
            (r45.patch_local_prop_r45, _LOCAL_PROP_R44, 'LOCAL_PROP_R44_SHA256', 'local.prop'),
            (r45.patch_dual_sensor_r45, _DUAL_SENSOR_R44, 'DUAL_SENSOR_R44_SHA256', 'DualSensorConfig.xml'),
            (r45.patch_refresh_sync_r45, _REFRESH_R44, 'REFRESH_SCRIPT_R44_SHA256', 'refresh script'),
        )
        for transform, raw, source_pin, label in cases:
            with self.subTest(label=label):
                message = rf'^Patched {re.escape(label)} SHA-256 does not match r45 release pin$'
                with patch.object(r45, source_pin, sha256(raw).hexdigest()):
                    with self.assertRaisesRegex(ValueError, message):
                        transform(raw)


def _write_manifest(path, dirs, files):
    """写入临时清单并返回原始字节的哈希。"""
    raw = json.dumps({'dirs': dirs, 'files': files}).encode('utf-8')
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


class StageR45SystemManifestTest(unittest.TestCase):
    def test_relocated_ai_manifest_maps_every_real_directory_and_file(self):
        original = json.loads(r45.AI_MANIFEST_PATH.read_bytes())
        relocated = r45.relocated_ai_manifest()
        old_prefix = 'product_h/region_comm/china/app/'
        new_prefix = 'product_h/app/'
        self.assertEqual(len(relocated['removed_dirs']), 7)
        self.assertEqual(len(relocated['added_dirs']), 7)
        self.assertEqual(len(relocated['removed_files']), 109)
        self.assertEqual(len(relocated['added_files']), 109)
        self.assertEqual(relocated['removed_dirs'], original['dirs'])
        self.assertEqual(relocated['removed_files'], original['files'])
        for path in original['dirs'] + list(original['files']):
            with self.subTest(path=path):
                self.assertTrue(path.startswith(old_prefix))
        self.assertEqual(
            relocated['added_dirs'],
            [new_prefix + path[len(old_prefix):] for path in original['dirs']],
        )
        self.assertEqual(
            relocated['added_files'],
            {
                new_prefix + path[len(old_prefix):]: {
                    'src_rel': path[len('product_h/'):],
                    'size': meta['size'],
                    'sha256': meta['sha256'],
                }
                for path, meta in original['files'].items()
            },
        )

    def test_relocated_ai_manifest_rejects_out_of_prefix_directory_or_file(self):
        good_dir = 'product_h/region_comm/china/app/VoiceEngine'
        bad_dir = 'product_h/region_comm/china/app_extra/VoiceEngine'
        bad_file = 'product_h/app/VoiceEngine/VoiceEngine.apk'
        meta = {'size': 0, 'sha256': sha256(b'').hexdigest()}
        cases = (
            ([bad_dir], {f'{good_dir}/VoiceEngine.apk': meta}, bad_dir),
            ([good_dir], {bad_file: meta}, bad_file),
        )
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'manifest.json'
            for dirs, files, invalid in cases:
                with self.subTest(path=invalid):
                    digest = _write_manifest(path, dirs, files)
                    with patch.object(r44, 'AI_MANIFEST_SHA256', digest):
                        message = rf'^AI manifest path is outside old prefix: {re.escape(invalid)}$'
                        with self.assertRaisesRegex(ValueError, message):
                            r45.relocated_ai_manifest(path)


class StageR45SystemTarTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        root = Path(tmp)
        self.product_root = root / 'honor_product_h'
        self.manifest_path = root / 'manifest.json'
        self.archive_path = root / 'system.tar'
        self.dirs = ['VoiceEngine', 'VoiceEngine/lib']
        self.payloads = {
            'VoiceEngine/lib/libvoice.so': bytes(range(256)) * 4097,
            'VoiceEngine/VoiceEngine.apk': b'PK\x03\x04\x00\xff\r\n',
        }
        old_root = self.product_root / 'region_comm/china/app'
        files = {}
        for relative, payload in self.payloads.items():
            source = old_root / relative
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_bytes(payload)
            files[f'product_h/region_comm/china/app/{relative}'] = {
                'size': len(payload),
                'sha256': sha256(payload).hexdigest(),
            }
        digest = _write_manifest(
            self.manifest_path,
            [f'product_h/region_comm/china/app/{relative}' for relative in self.dirs],
            files,
        )
        self.enterContext(patch.object(r44, 'AI_MANIFEST_SHA256', digest))
        self.apk_source = old_root / 'VoiceEngine/VoiceEngine.apk'
        self.apk_payload = self.payloads['VoiceEngine/VoiceEngine.apk']

    def _append(self):
        with tarfile.open(self.archive_path, 'w', format=tarfile.PAX_FORMAT) as archive:
            return r45.append_relocated_ai_engines_to_tar(archive, self.product_root, self.manifest_path)

    def test_append_relocated_ai_engines_writes_exact_members_metadata_and_hashes(self):
        dirs, hashes = self._append()
        expected_dirs = [f'product_h/app/{relative}' for relative in self.dirs]
        expected_files = {f'product_h/app/{relative}': payload for relative, payload in self.payloads.items()}
        self.assertEqual(dirs, expected_dirs)
        self.assertEqual(hashes, {path: sha256(payload).hexdigest() for path, payload in expected_files.items()})
        with tarfile.open(self.archive_path, 'r') as archive:
            expected_names = ['./' + path for path in expected_dirs + list(expected_files)]
            self.assertCountEqual(archive.getnames(), expected_names)
            for member in archive.getmembers():
                with self.subTest(member=member.name):
                    self.assertEqual((member.uid, member.gid), (0, 0))
                    self.assertEqual((member.uname, member.gname), ('root', 'root'))
                    self.assertEqual(member.mtime, r45.SYSTEM_MTIME)
                    self.assertEqual(
                        member.pax_headers.get('SCHILY.xattr.security.selinux'),
                        'u:object_r:system_file:s0',
                    )
                    path = member.name.removeprefix('./')
                    if path in expected_dirs:
                        self.assertTrue(member.isdir())
                        self.assertEqual(member.mode, 0o755)
                        self.assertEqual(member.size, 0)
                    else:
                        self.assertEqual(member.type, tarfile.REGTYPE)
                        self.assertEqual(member.mode, 0o644)
                        payload = expected_files[path]
                        self.assertEqual(member.size, len(payload))
                        with archive.extractfile(member) as handle:
                            self.assertEqual(handle.read(), payload)

    def test_append_relocated_ai_engines_rejects_missing_source(self):
        self.apk_source.unlink()
        with self.assertRaisesRegex(FileNotFoundError, rf'^Missing source AI engine file: {re.escape(str(self.apk_source))}$'):
            self._append()

    def test_append_relocated_ai_engines_rejects_source_size_mismatch(self):
        self.apk_source.write_bytes(self.apk_payload + b'\x00')
        with self.assertRaisesRegex(ValueError, r'^Size mismatch at product_h/app/VoiceEngine/VoiceEngine\.apk$'):
            self._append()

    def test_append_relocated_ai_engines_rejects_same_size_source_hash_mismatch(self):
        tampered = b'\x00' + self.apk_payload[1:]
        self.apk_source.write_bytes(tampered)
        actual = sha256(tampered).hexdigest()
        expected = sha256(self.apk_payload).hexdigest()
        message = rf'^SHA-256 mismatch at product_h/app/VoiceEngine/VoiceEngine\.apk: {actual} != {expected}$'
        with self.assertRaisesRegex(ValueError, message):
            self._append()


if __name__ == '__main__':
    unittest.main()
