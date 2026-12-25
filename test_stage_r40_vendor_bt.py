"""r40 蓝牙 A2DP 音频修复单元测试：关闭重复硬件卸载开关并切换至标准 bluetooth 模块。"""

from hashlib import sha256
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import stage_r40_vendor_bt as vbt


def _sample_vendor_prop() -> bytes:
    return b'''# block 1
ro.bluetooth.a2dp_offload.supported=true
persist.bluetooth.a2dp_offload.disabled=false
vendor.audio.feature.a2dp_offload.enable=true
# block 2 (duplicated in real vendor build.prop)
ro.bluetooth.a2dp_offload.supported=true
persist.bluetooth.a2dp_offload.disabled=false
vendor.audio.feature.a2dp_offload.enable=true
'''


def _sample_policy(with_qti_module: bool) -> bytes:
    qti = b'''        <!-- A2DP Audio HAL -->
        <module name="bluetooth_qti" halVersion="2.0">
            <mixPorts>
                <mixPort name="a2dp output" role="source"/>
            </mixPorts>
            <devicePorts>
                <devicePort tagName="BT A2DP Out" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP" role="sink" encodedFormats="AUDIO_FORMAT_FORCE_AOSP">
                    <profile name="" format="AUDIO_FORMAT_PCM_16_BIT" samplingRates="44100,48000" channelMasks="AUDIO_CHANNEL_OUT_STEREO"/>
                </devicePort>
            </devicePorts>
            <routes>
                <route type="mix" sink="BT A2DP Out" sources="a2dp output"/>
            </routes>
        </module>

''' if with_qti_module else b''
    return b'''<?xml version="1.0" encoding="UTF-8"?>
<audioPolicyConfiguration version="7.0">
    <modules>
        <module name="primary" halVersion="2.0">
            <devicePorts>
                <devicePort tagName="BT SCO" type="AUDIO_DEVICE_OUT_BLUETOOTH_SCO" role="sink"/>
                <devicePort tagName="BT A2DP Out" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP" role="sink"
                            encodedFormats="AUDIO_FORMAT_SBC AUDIO_FORMAT_AAC">
                    <profile name="" format="AUDIO_FORMAT_PCM_16_BIT" samplingRates="48000" channelMasks="AUDIO_CHANNEL_OUT_STEREO"/>
                </devicePort>
                <devicePort tagName="BT A2DP Headphones" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP_HEADPHONES" role="sink"
                            encodedFormats="AUDIO_FORMAT_SBC AUDIO_FORMAT_AAC">
                    <profile name="" format="AUDIO_FORMAT_PCM_16_BIT" samplingRates="48000" channelMasks="AUDIO_CHANNEL_OUT_STEREO"/>
                </devicePort>
                <devicePort tagName="BT A2DP Speaker" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP_SPEAKER" role="sink"
                            encodedFormats="AUDIO_FORMAT_SBC AUDIO_FORMAT_AAC">
                    <profile name="" format="AUDIO_FORMAT_PCM_16_BIT" samplingRates="48000" channelMasks="AUDIO_CHANNEL_OUT_STEREO"/>
                </devicePort>
            </devicePorts>
            <routes>
                <route type="mix" sink="BT A2DP Out"
                       sources="primary output,deep_buffer"/>
                <route type="mix" sink="BT A2DP Headphones"
                       sources="primary output,deep_buffer"/>
                <route type="mix" sink="BT A2DP Speaker"
                       sources="primary output,deep_buffer"/>
            </routes>
        </module>

''' + qti + b'''        <!-- Usb Audio HAL -->
        <module name="usb" halVersion="2.0"/>
    </modules>
</audioPolicyConfiguration>
'''


class StageR40VendorBtTests(unittest.TestCase):
    def test_patch_vendor_bt_prop_updates_both_duplicate_blocks(self):
        sample = _sample_vendor_prop()
        with patch.object(vbt, 'PROP_SHA256', sha256(sample).hexdigest()):
            out = vbt.patch_vendor_bt_prop(sample)
        self.assertEqual(out.count(b'ro.bluetooth.a2dp_offload.supported=false'), 2)
        self.assertEqual(out.count(b'persist.bluetooth.a2dp_offload.disabled=true'), 2)
        self.assertEqual(out.count(b'vendor.audio.feature.a2dp_offload.enable=false'), 2)

    def test_patch_audio_policy_qssi_replaces_bluetooth_qti(self):
        sample = _sample_policy(with_qti_module=True)
        with patch.object(vbt, 'POLICY_QSSI_SHA256', sha256(sample).hexdigest()):
            out = vbt.patch_audio_policy_qssi(sample)
        root = ET.fromstring(out)
        names = [m.get('name') for m in root.findall('./modules/module')]
        self.assertEqual(names, ['primary', 'bluetooth', 'usb'])

    def test_patch_audio_policy_ukee_inserts_bluetooth_module(self):
        sample = _sample_policy(with_qti_module=False)
        with patch.object(vbt, 'POLICY_UKEE_SHA256', sha256(sample).hexdigest()):
            out = vbt.patch_audio_policy_ukee(sample)
        root = ET.fromstring(out)
        names = [m.get('name') for m in root.findall('./modules/module')]
        self.assertEqual(names, ['primary', 'bluetooth', 'usb'])

    def test_rejects_missing_duplicate_prop(self):
        bad = b'ro.bluetooth.a2dp_offload.supported=true\npersist.bluetooth.a2dp_offload.disabled=false\n'
        with patch.object(vbt, 'PROP_SHA256', sha256(bad).hexdigest()):
            with self.assertRaises(ValueError):
                vbt.patch_vendor_bt_prop(bad)


if __name__ == '__main__':
    unittest.main()
