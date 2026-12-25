"""r40 蓝牙 A2DP 音频修复：关闭高通私有卸载死锁，切至原生 AOSP 标准 bluetooth 模块。"""

from hashlib import sha256
import re
from xml.etree import ElementTree as ET

PROP_PATH = 'build.prop'
PROP_SHA256 = '2f0063cd90718c13486235880584e0cf45cec8983e7851b9ed7d194a416f5594'

POLICY_QSSI_PATH = 'etc/audio/sku_ukee_qssi/audio_policy_configuration.xml'
POLICY_QSSI_SHA256 = '4531c3a7a8271fd96d0b35af6d430712b9a328a0166377c368f7e399ba205cd3'

POLICY_UKEE_PATH = 'etc/audio/sku_ukee/audio_policy_configuration.xml'
POLICY_UKEE_SHA256 = 'd3f67c44c4411eca015abb8da33e8bc494d7236ad7a07ce138c822948e101302'

# 标准 AOSP 蓝牙音频模块：由 vendor 原生自带的 audio.bluetooth.default.so 与
# android.hardware.bluetooth.audio@2.0-impl.so 承接，直接对接荣耀 Bluetooth APEX 软编栈。
_AOSP_BT_MODULE = b'''        <!-- A2DP Audio HAL -->
        <module name="bluetooth" halVersion="2.0">
            <mixPorts>
                <mixPort name="a2dp output" role="source"/>
                <mixPort name="a2dp input" role="sink">
                    <profile name="" format="AUDIO_FORMAT_PCM_16_BIT"
                             samplingRates="44100 48000" channelMasks="AUDIO_CHANNEL_IN_MONO AUDIO_CHANNEL_IN_STEREO"/>
                </mixPort>
            </mixPorts>

            <devicePorts>
                <devicePort tagName="BT A2DP Out" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP" role="sink">
                    <profile name="" format="AUDIO_FORMAT_PCM_16_BIT"
                             samplingRates="44100 48000 88200 96000"
                             channelMasks="AUDIO_CHANNEL_OUT_STEREO"/>
                    <profile name="" format="AUDIO_FORMAT_PCM_24_BIT_PACKED"
                             samplingRates="44100 48000 88200 96000"
                             channelMasks="AUDIO_CHANNEL_OUT_STEREO"/>
                </devicePort>
                <devicePort tagName="BT A2DP Headphones" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP_HEADPHONES" role="sink">
                    <profile name="" format="AUDIO_FORMAT_PCM_16_BIT"
                             samplingRates="44100 48000 88200 96000"
                             channelMasks="AUDIO_CHANNEL_OUT_STEREO"/>
                    <profile name="" format="AUDIO_FORMAT_PCM_24_BIT_PACKED"
                             samplingRates="44100 48000 88200 96000"
                             channelMasks="AUDIO_CHANNEL_OUT_STEREO"/>
                </devicePort>
                <devicePort tagName="BT A2DP Speaker" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP_SPEAKER" role="sink">
                    <profile name="" format="AUDIO_FORMAT_PCM_16_BIT"
                             samplingRates="44100 48000 88200 96000"
                             channelMasks="AUDIO_CHANNEL_OUT_STEREO"/>
                    <profile name="" format="AUDIO_FORMAT_PCM_24_BIT_PACKED"
                             samplingRates="44100 48000 88200 96000"
                             channelMasks="AUDIO_CHANNEL_OUT_STEREO"/>
                </devicePort>
                <devicePort tagName="BT A2DP In" type="AUDIO_DEVICE_IN_BLUETOOTH_A2DP" role="source">
                    <profile name="" format="AUDIO_FORMAT_PCM_16_BIT"
                             samplingRates="44100 48000" channelMasks="AUDIO_CHANNEL_IN_MONO AUDIO_CHANNEL_IN_STEREO"/>
                </devicePort>
            </devicePorts>

            <routes>
                <route type="mix" sink="BT A2DP Out"
                       sources="a2dp output"/>
                <route type="mix" sink="BT A2DP Headphones"
                       sources="a2dp output"/>
                <route type="mix" sink="BT A2DP Speaker"
                       sources="a2dp output"/>
                <route type="mix" sink="a2dp input"
                       sources="BT A2DP In"/>
            </routes>
        </module>'''

_PROP_UPDATES = {
    b'ro.bluetooth.a2dp_offload.supported': (b'true', b'false', 2),
    b'persist.bluetooth.a2dp_offload.disabled': (b'false', b'true', 2),
    b'vendor.audio.feature.a2dp_offload.enable': (b'true', b'false', 2),
}

_PRIMARY_A2DP_PORTS = re.compile(
    rb'                <devicePort tagName="BT A2DP Out" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP" role="sink"\r?\n'
    rb'                            encodedFormats="AUDIO_FORMAT_SBC[^"]*">.*?</devicePort>\r?\n'
    rb'                <devicePort tagName="BT A2DP Headphones" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP_HEADPHONES" role="sink"\r?\n'
    rb'                            encodedFormats="AUDIO_FORMAT_SBC[^"]*">.*?</devicePort>\r?\n'
    rb'                <devicePort tagName="BT A2DP Speaker" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP_SPEAKER" role="sink"\r?\n'
    rb'                            encodedFormats="AUDIO_FORMAT_SBC[^"]*">.*?</devicePort>\r?\n',
    re.DOTALL,
)

_PRIMARY_A2DP_ROUTES = re.compile(
    rb'                <route type="mix" sink="BT A2DP Out"\r?\n                       sources="[^"]+"/>\r?\n'
    rb'                <route type="mix" sink="BT A2DP Headphones"\r?\n                       sources="[^"]+"/>\r?\n'
    rb'                <route type="mix" sink="BT A2DP Speaker"\r?\n                       sources="[^"]+"/>\r?\n',
)

_QTI_BT_MODULE = re.compile(
    rb'        <!-- A2DP Audio HAL -->\r?\n        <module name="bluetooth_qti" halVersion="2\.0">.*?</module>',
    re.DOTALL,
)

_USB_ANCHOR = b'        <!-- Usb Audio HAL -->'

_A2DP_OUT_TYPES = {
    'AUDIO_DEVICE_OUT_BLUETOOTH_A2DP',
    'AUDIO_DEVICE_OUT_BLUETOOTH_A2DP_HEADPHONES',
    'AUDIO_DEVICE_OUT_BLUETOOTH_A2DP_SPEAKER',
}


def patch_vendor_bt_prop(content: bytes) -> bytes:
    """关闭 vendor build.prop 中全部重复的 A2DP 硬件卸载开关。"""
    digest = sha256(content).hexdigest()
    if digest != PROP_SHA256:
        raise ValueError(f'r31 vendor {PROP_PATH} SHA-256 {digest} does not match {PROP_SHA256}')

    counts = {key: 0 for key in _PROP_UPDATES}
    output = []
    for line in content.splitlines(keepends=True):
        body = line.rstrip(b'\r\n')
        ending = line[len(body):]
        key, sep, value = body.partition(b'=')
        key_stripped = key.strip()
        if sep and key_stripped in _PROP_UPDATES:
            expected_old, replacement, _ = _PROP_UPDATES[key_stripped]
            if value != expected_old:
                raise ValueError(f'Unexpected value for {key_stripped.decode()}: {value.decode()}')
            counts[key_stripped] += 1
            output.append(key_stripped + b'=' + replacement + ending)
        else:
            output.append(line)

    for key, (_, _, expected_count) in _PROP_UPDATES.items():
        if counts[key] != expected_count:
            raise ValueError(f'Expected {expected_count} entries for {key.decode()}, got {counts[key]}')
    return b''.join(output)


def _validate_policy_xml(content: bytes, label: str) -> None:
    """核验修改后的音频策略 XML：结构合法、无重复模块、A2DP 输出仅挂载在 bluetooth 模块。"""
    root = ET.fromstring(content)
    modules = root.findall('./modules/module')
    names = [m.get('name') for m in modules]
    if len(names) != len(set(names)):
        raise ValueError(f'Duplicate module names in {label}: {names}')
    if 'bluetooth_qti' in names:
        raise ValueError(f'Unexpected inline bluetooth_qti module remaining in {label}')
    if 'primary' not in names or 'bluetooth' not in names:
        raise ValueError(f'Missing primary or bluetooth module in {label}: {names}')

    by_name = {m.get('name'): m for m in modules}
    primary = by_name['primary']
    for port in primary.findall('./devicePorts/devicePort'):
        if port.get('type') in _A2DP_OUT_TYPES:
            raise ValueError(f'Primary module still exposes A2DP sink {port.get("tagName")} in {label}')
    for route in primary.findall('./routes/route'):
        if route.get('sink') in {'BT A2DP Out', 'BT A2DP Headphones', 'BT A2DP Speaker'}:
            raise ValueError(f'Primary module still routes to {route.get("sink")} in {label}')
    # 确保 BT SCO 通话端口完整保留
    sco_types = {p.get('type') for p in primary.findall('./devicePorts/devicePort')}
    if 'AUDIO_DEVICE_OUT_BLUETOOTH_SCO' not in sco_types:
        raise ValueError(f'BT SCO output port missing from primary module in {label}')

    bt = by_name['bluetooth']
    bt_ports = {p.get('type'): p for p in bt.findall('./devicePorts/devicePort')}
    if not _A2DP_OUT_TYPES.issubset(bt_ports):
        raise ValueError(f'Bluetooth module missing A2DP sinks in {label}')
    for dtype in _A2DP_OUT_TYPES:
        port = bt_ports[dtype]
        if port.get('encodedFormats'):
            raise ValueError(f'Unexpected encodedFormats on {dtype} in {label}')
        formats = {prof.get('format') for prof in port.findall('profile')}
        if {'AUDIO_FORMAT_PCM_16_BIT', 'AUDIO_FORMAT_PCM_24_BIT_PACKED'} != formats:
            raise ValueError(f'Unexpected PCM formats on {dtype} in {label}: {formats}')


def patch_audio_policy_qssi(content: bytes) -> bytes:
    """改造 sku_ukee_qssi 主音频策略：移出 primary A2DP 并将 bluetooth_qti 切为标准 bluetooth。"""
    digest = sha256(content).hexdigest()
    if digest != POLICY_QSSI_SHA256:
        raise ValueError(f'r31 vendor {POLICY_QSSI_PATH} SHA-256 {digest} does not match {POLICY_QSSI_SHA256}')

    patched, n1 = _PRIMARY_A2DP_PORTS.subn(b'', content)
    patched, n2 = _PRIMARY_A2DP_ROUTES.subn(b'', patched)
    patched, n3 = _QTI_BT_MODULE.subn(_AOSP_BT_MODULE, patched)
    if (n1, n2, n3) != (1, 1, 1):
        raise ValueError(f'Expected (1, 1, 1) replacements in {POLICY_QSSI_PATH}, got {(n1, n2, n3)}')
    _validate_policy_xml(patched, POLICY_QSSI_PATH)
    return patched


def patch_audio_policy_ukee(content: bytes) -> bytes:
    """改造 sku_ukee 回退音频策略：移出 primary A2DP 并插入标准 bluetooth 模块。"""
    digest = sha256(content).hexdigest()
    if digest != POLICY_UKEE_SHA256:
        raise ValueError(f'r31 vendor {POLICY_UKEE_PATH} SHA-256 {digest} does not match {POLICY_UKEE_SHA256}')

    patched, n1 = _PRIMARY_A2DP_PORTS.subn(b'', content)
    patched, n2 = _PRIMARY_A2DP_ROUTES.subn(b'', patched)
    if (n1, n2) != (1, 1) or patched.count(_USB_ANCHOR) != 1:
        raise ValueError(f'Unexpected match counts in {POLICY_UKEE_PATH}: {(n1, n2)}')
    patched = patched.replace(_USB_ANCHOR, _AOSP_BT_MODULE + b'\n\n' + _USB_ANCHOR, 1)
    _validate_policy_xml(patched, POLICY_UKEE_PATH)
    return patched


TRANSFORMS = {
    PROP_PATH: patch_vendor_bt_prop,
    POLICY_QSSI_PATH: patch_audio_policy_qssi,
    POLICY_UKEE_PATH: patch_audio_policy_ukee,
}

PROP_PATCHED_SHA256 = '25936cab43fbd500242566df9299d96e87ab061927a712c0d640d81e1b1d77ff'
POLICY_QSSI_PATCHED_SHA256 = '4a30487a48f084a59ad6fefd40d56b3e911577de5ad2014067fcb04dfe99a778'
POLICY_UKEE_PATCHED_SHA256 = 'cd11ab499c01bf18490ebd584bca48a3f8dfcb9e68c785dba9504e9b81474649'

EXPECTED_SHA256 = {
    PROP_PATH: PROP_PATCHED_SHA256,
    POLICY_QSSI_PATH: POLICY_QSSI_PATCHED_SHA256,
    POLICY_UKEE_PATH: POLICY_UKEE_PATCHED_SHA256,
}
