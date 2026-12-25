"""Verify the r39 byte-level rear camera edit and its guards."""

from hashlib import sha256
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import stage_r39_camera_profiles as stage

PREFIX = b'''<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE MediaSettings [<!ELEMENT MediaSettings ANY>]>
<MediaSettings>
    <CamcorderProfiles cameraId="0">
        <EncoderProfile quality="1080p" fileFormat="mp4" duration="60">
            <Video codec="h264" bitRate="20000000" width="1920" height="1080" frameRate="30" />
            <Audio codec="aac" bitRate="96000" sampleRate="48000" channels="2" />
        </EncoderProfile>'''
DONOR = b'''
        <EncoderProfile quality="2160p" fileFormat="mp4" duration="30">
            <Video codec="h264"
                   bitRate="50000000"
                   width="3840"
                   height="2160"
                   frameRate="30" />
            <Audio codec="aac"
                   bitRate="156000"
                   sampleRate="48000"
                   channels="2" />
        </EncoderProfile>'''
OTHER_PROFILES = b'''
        <!-- Keep the following camera 0 entry immediately after the new profile. -->
        <ImageEncoding quality="90"/>
    </CamcorderProfiles>
    <CamcorderProfiles cameraId="1">
        <EncoderProfile quality="2160p" fileFormat="mp4" duration="30">
            <Video codec="hevc" bitRate="42000000" width="3840" height="2160" frameRate="30"/>
            <Audio codec="aac" bitRate="96000" sampleRate="48000" channels="1"/>
        </EncoderProfile>
    </CamcorderProfiles>
    <!-- <VideoEncoderCap name="h264" enabled="true" maxBitRate="20000000" /> -->
'''
H264_CAP = b'''    <VideoEncoderCap name="h264" enabled="true"
        maxBitRate='20000000' minBitRate="64000" maxFrameWidth = "1920"
        maxFrameHeight="1080" maxFrameRate="60" minFrameWidth="176" minFrameHeight="144"
        note='keep maxFrameWidth="1920" >' />'''
PATCHED_H264_CAP = b'''    <VideoEncoderCap name="h264" enabled="true"
        maxBitRate='50000000' minBitRate="64000" maxFrameWidth = "3840"
        maxFrameHeight="2160" maxFrameRate="60" minFrameWidth="176" minFrameHeight="144"
        note='keep maxFrameWidth="1920" >' />'''
SUFFIX = b'''
    <VideoEncoderCap name="hevc" enabled="true" maxBitRate="20000000"
        maxFrameWidth="1920" maxFrameHeight="1080"/>
    <AudioEncoderCap name="aac" enabled="true" maxBitRate="320000"/>
</MediaSettings>
'''
SOURCE = PREFIX + OTHER_PROFILES + H264_CAP + SUFFIX
EXPECTED = PREFIX + DONOR + OTHER_PROFILES + PATCHED_H264_CAP + SUFFIX


class CameraProfilesTest(unittest.TestCase):
    def test_patch_preserves_all_bytes_outside_profile_insertion_and_h264_maxima(self):
        self.assertEqual(stage.PROFILE_PATH, 'etc/media_profiles_V1_0.xml')
        self.assertEqual(stage.PROFILE_SHA256, 'baad2c3bd059854b1af8930a42ec218bd11a705cafc5053184ab702e93d422f7')
        for newline in (b'\n', b'\r\n'):
            source = SOURCE.replace(b'\n', newline)
            expected = EXPECTED.replace(b'\n', newline)
            with self.subTest(newline=newline), patch.multiple(
                stage, PROFILE_SHA256=sha256(source).hexdigest(), PROFILE_PATCHED_SHA256=sha256(expected).hexdigest(),
            ):
                self.assertEqual(stage.patch_profiles(source), expected)

    def test_rear_2160p_profile_has_requested_video_and_audio_settings(self):
        with patch.multiple(stage, PROFILE_SHA256=sha256(SOURCE).hexdigest(),
                            PROFILE_PATCHED_SHA256=sha256(EXPECTED).hexdigest()):
            root = ET.fromstring(stage.patch_profiles(SOURCE))
        rear, front = root.findall('CamcorderProfiles')
        self.assertEqual([rear.get('cameraId'), front.get('cameraId')], ['0', '1'])
        self.assertEqual([profile.get('quality') for profile in rear.findall('EncoderProfile')], ['1080p', '2160p'])
        profile = rear.findall('EncoderProfile')[1]
        self.assertEqual(profile.attrib, {'quality': '2160p', 'fileFormat': 'mp4', 'duration': '30'})
        self.assertEqual(profile.find('Video').attrib, {
            'codec': 'h264', 'bitRate': '50000000', 'width': '3840', 'height': '2160', 'frameRate': '30',
        })
        self.assertEqual(profile.find('Audio').attrib, {
            'codec': 'aac', 'bitRate': '156000', 'sampleRate': '48000', 'channels': '2',
        })

    def test_preserves_an_existing_cap_above_the_profile_requirement(self):
        source = SOURCE.replace(b"maxBitRate='20000000'", b"maxBitRate='75000000'")
        expected = EXPECTED.replace(b"maxBitRate='50000000'", b"maxBitRate='75000000'")
        with patch.multiple(stage, PROFILE_SHA256=sha256(source).hexdigest(),
                            PROFILE_PATCHED_SHA256=sha256(expected).hexdigest()):
            self.assertEqual(stage.patch_profiles(source), expected)

    def test_rejects_unpinned_input(self):
        with self.assertRaisesRegex(ValueError, 'media_profiles_V1_0.xml SHA-256'):
            stage.patch_profiles(SOURCE)

    def test_rejects_a_mismatched_output_hash(self):
        with patch.multiple(stage, PROFILE_SHA256=sha256(SOURCE).hexdigest(),
                            PROFILE_PATCHED_SHA256=sha256(EXPECTED + b'\n').hexdigest()):
            with self.assertRaisesRegex(ValueError, 'r39 .* SHA-256'):
                stage.patch_profiles(SOURCE)

    def test_rejects_unexpected_structure_even_if_repinned(self):
        cases = (
            (SOURCE[:-4], 'Malformed XML'),
            (SOURCE.replace(b'cameraId="0"', b'cameraId="2"'), 'one camera 0 CamcorderProfiles'),
            (SOURCE.replace(b'cameraId="1"', b'cameraId="0"'), 'one camera 0 CamcorderProfiles'),
            (SOURCE.replace(b'quality="1080p"', b'quality="720p"'), 'one 1080p profile'),
            (EXPECTED, 'no 2160p profile'),
            (SOURCE.replace(b'frameRate="30"', b'frameRate="60"', 1), '1920x1080 30 FPS profile'),
            (SOURCE.replace(H264_CAP, H264_CAP + b'\n' + H264_CAP), 'one enabled H264 encoder cap'),
            (SOURCE.replace(b'maxFrameHeight="1080"', b'maxFrameHeight="other"', 1), 'numeric H264 maxFrameHeight'),
        )
        for source, message in cases:
            with self.subTest(message=message), patch.object(stage, 'PROFILE_SHA256', sha256(source).hexdigest()):
                with self.assertRaisesRegex(ValueError, message):
                    stage.patch_profiles(source)


if __name__ == '__main__':
    unittest.main()
