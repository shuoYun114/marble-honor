"""r40 ODM 媒体配置 60 FPS 编码上限单元测试。"""

from hashlib import sha256
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import stage_r40_odm_camera as ocam


def _sample_r39_odm_xml() -> bytes:
    return b'''<?xml version="1.0" encoding="utf-8"?>
<MediaSettings>
    <CamcorderProfiles cameraId="0">
        <EncoderProfile quality="1080p" fileFormat="mp4" duration="30">
            <Video codec="h264" bitRate="20000000" width="1920" height="1080" frameRate="30" />
        </EncoderProfile>
        <EncoderProfile quality="2160p" fileFormat="mp4" duration="30">
            <Video codec="h264" bitRate="50000000" width="3840" height="2160" frameRate="30" />
        </EncoderProfile>
    </CamcorderProfiles>
    <VideoEncoderCap name="h264" enabled="true"
        minBitRate="64000" maxBitRate="50000000"
        minFrameWidth="176" maxFrameWidth="3840"
        minFrameHeight="144" maxFrameHeight="2160"
        minFrameRate="15" maxFrameRate="30" />
</MediaSettings>
'''


class StageR40OdmCameraTests(unittest.TestCase):
    def test_patch_profiles_60fps_raises_h264_max_frame_rate(self):
        sample = _sample_r39_odm_xml()
        with patch.object(ocam, 'PROFILE_SHA256', sha256(sample).hexdigest()):
            out = ocam.patch_profiles_60fps(sample)
        root = ET.fromstring(out)
        h264 = root.find('VideoEncoderCap[@name="h264"]')
        self.assertEqual(h264.get('maxFrameRate'), '60')
        self.assertEqual(h264.get('maxFrameWidth'), '3840')
        self.assertEqual(h264.get('maxFrameHeight'), '2160')
        self.assertIsNotNone(root.find('CamcorderProfiles[@cameraId="0"]/EncoderProfile[@quality="2160p"]'))

    def test_rejects_wrong_baseline_digest(self):
        with self.assertRaises(ValueError):
            ocam.patch_profiles_60fps(_sample_r39_odm_xml())


if __name__ == '__main__':
    unittest.main()
