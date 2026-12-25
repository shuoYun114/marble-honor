"""r44 system 分区修复单元测试：红外/距离/音频/FAS 属性、相机 cpuctl 权限及通用 AI 引擎过滤与流式回填。"""

from hashlib import sha256
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import stage_r44_system as rs


def _sample_local_prop() -> bytes:
    return (
        b'msc.perf.fas_enable=2\n'
        b'msc.sensor.ir_back=true\n'
        b'msc.sensor.psensor.full_ultrasonic=1\n'
        b'ro.audio.spatializer_enabled=true\n'
    )


def _sample_init_rc() -> bytes:
    return (
        b'on init\n'
        b'    mkdir /dev/cpuctl/camera-daemon\n'
        b'    chown system system /dev/cpuctl/camera-daemon\n'
        b'    chown system system /dev/cpuctl/camera-daemon/tasks\n'
        b'    chown system system /dev/cpuctl/camera-daemon/cgroup.procs\n'
        b'    chmod 0664 /dev/cpuctl/camera-daemon/tasks\n'
        b'    chmod 0664 /dev/cpuctl/camera-daemon/cgroup.procs\n'
        b'    mkdir /dev/cpuctl/graphics\n'
    )


class StageR44SystemTest(unittest.TestCase):
    def test_patch_local_prop_r44_updates_all_four_keys(self):
        raw = _sample_local_prop()
        expected = (
            b'msc.perf.fas_enable=0\n'
            b'msc.sensor.ir_back=false\n'
            b'msc.sensor.psensor.full_ultrasonic=0\n'
            b'ro.audio.spatializer_enabled=false\n'
        )
        with patch.object(rs, 'LOCAL_PROP_R43_SHA256', sha256(raw).hexdigest()), \
             patch.object(rs, 'LOCAL_PROP_R44_SHA256', sha256(expected).hexdigest()):
            out = rs.patch_local_prop_r44(raw)
        self.assertEqual(out, expected)

    def test_patch_hw_init_rc_r44_adds_camera_daemon_cpu_shares_permissions(self):
        raw = _sample_init_rc()
        expected = raw.replace(
            b'    chmod 0664 /dev/cpuctl/camera-daemon/cgroup.procs\n',
            b'    chmod 0664 /dev/cpuctl/camera-daemon/cgroup.procs\n'
            b'    chown system system /dev/cpuctl/camera-daemon/cpu.shares\n'
            b'    chmod 0664 /dev/cpuctl/camera-daemon/cpu.shares\n',
        )
        with patch.object(rs, 'HW_INIT_RC_R43_SHA256', sha256(raw).hexdigest()), \
             patch.object(rs, 'HW_INIT_RC_R44_SHA256', sha256(expected).hexdigest()):
            out = rs.patch_hw_init_rc_r44(raw)
        self.assertEqual(out, expected)

    def test_is_incompatible_ai_asset_filters_sm8750_and_qnn_only(self):
        self.assertTrue(rs.is_incompatible_ai_asset('voice-personal-tts-sm8750.apk'))
        self.assertTrue(rs.is_incompatible_ai_asset('facefraud-sm8750GPU.odex'))
        self.assertTrue(rs.is_incompatible_ai_asset('voice-multilingual-translation-qnn_2_31.apk'))
        self.assertFalse(rs.is_incompatible_ai_asset('VoiceEngine.apk'))
        self.assertFalse(rs.is_incompatible_ai_asset('voice-superfull.apk'))
        self.assertFalse(rs.is_incompatible_ai_asset('docscan-cpu.apk'))
        self.assertFalse(rs.is_incompatible_ai_asset('cloudplugin.apk'))

    def test_append_ai_engines_to_tar_streams_and_verifies_hashes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            ph = root / 'product_h'
            src_dir = ph / 'region_comm/china/app/VoiceEngine'
            src_dir.mkdir(parents=True)
            apk_data = b'dummy-voice-engine-payload'
            (src_dir / 'VoiceEngine.apk').write_bytes(apk_data)
            manifest = {
                'dirs': ['product_h/region_comm/china/app/VoiceEngine'],
                'files': {
                    'product_h/region_comm/china/app/VoiceEngine/VoiceEngine.apk': {
                        'size': len(apk_data),
                        'sha256': sha256(apk_data).hexdigest(),
                    }
                },
            }
            mpath = root / 'manifest.json'
            mraw = json.dumps(manifest).encode('utf-8')
            mpath.write_bytes(mraw)
            out_tar = root / 'out.tar'
            with patch.object(rs, 'AI_MANIFEST_SHA256', sha256(mraw).hexdigest()):
                with tarfile.open(out_tar, 'w', format=tarfile.PAX_FORMAT) as arc:
                    dirs, hashes = rs.append_ai_engines_to_tar(arc, ph, mpath)
            self.assertEqual(dirs, ['product_h/region_comm/china/app/VoiceEngine'])
            self.assertEqual(
                hashes,
                {'product_h/region_comm/china/app/VoiceEngine/VoiceEngine.apk': sha256(apk_data).hexdigest()},
            )
            with tarfile.open(out_tar, 'r') as arc:
                members = {m.name.removeprefix('./'): m for m in arc.getmembers()}
                d = members['product_h/region_comm/china/app/VoiceEngine']
                f = members['product_h/region_comm/china/app/VoiceEngine/VoiceEngine.apk']
                self.assertTrue(d.isdir())
                self.assertEqual(d.mode, 0o755)
                self.assertEqual(d.pax_headers.get('SCHILY.xattr.security.selinux'), rs.SYSTEM_LABEL)
                self.assertTrue(f.isfile())
                self.assertEqual(f.mode, 0o644)
                self.assertEqual(f.pax_headers.get('SCHILY.xattr.security.selinux'), rs.SYSTEM_LABEL)
                self.assertEqual(arc.extractfile(f).read(), apk_data)

    def test_real_manifest_matches_pin_and_contains_no_sm8750(self):
        manifest = rs.load_ai_manifest()
        self.assertEqual(len(manifest['dirs']), 7)
        self.assertEqual(len(manifest['files']), 109)


if __name__ == '__main__':
    unittest.main()
