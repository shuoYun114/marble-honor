"""r40 ODM 媒体配置增量修复：将 H.264 编码器最大帧率上限从 30 提升至 60 FPS。"""

from hashlib import sha256
import re
from xml.etree import ElementTree as ET
from xml.parsers import expat

from stage_r39_camera_profiles import PROFILE_PATH, PROFILE_PATCHED_SHA256 as PROFILE_SHA256

_CAP_TAG = re.compile(rb'''<VideoEncoderCap(?:[^<>"']|"[^"]*"|'[^']*')*>''')
_ATTRIBUTE = re.compile(rb'''\s+([^\s=]+)\s*=\s*(["'])(.*?)\2''', re.DOTALL)


def _locate_h264_cap(content: bytes):
    tree = ET.TreeBuilder()
    parser = expat.ParserCreate(namespace_separator='}')
    starts = {}

    def start(tag, attrs):
        starts[tree.start(tag, attrs)] = parser.CurrentByteIndex

    parser.StartElementHandler = start
    parser.EndElementHandler = tree.end
    try:
        parser.Parse(content, True)
    except expat.ExpatError as error:
        raise ValueError(f'Malformed XML in {PROFILE_PATH}: {error}') from error
    return tree.close(), starts


def patch_profiles_60fps(content: bytes) -> bytes:
    """在 r39 2160p 配置基础上放开 H.264 60 FPS 编码上限。"""
    digest = sha256(content).hexdigest()
    if digest != PROFILE_SHA256:
        raise ValueError(f'r39 {PROFILE_PATH} SHA-256 {digest} does not match {PROFILE_SHA256}')

    root, starts = _locate_h264_cap(content)
    caps = root.findall('VideoEncoderCap[@name="h264"]')
    if root.tag != 'MediaSettings' or len(caps) != 1 or caps[0].get('enabled') != 'true':
        raise ValueError(f'Expected one enabled H264 encoder cap in {PROFILE_PATH}')

    offset = starts[caps[0]]
    tag = _CAP_TAG.match(content, offset)
    if tag is None:
        raise ValueError(f'Cannot locate H264 encoder cap tag in {PROFILE_PATH}')
    attrs = {m[1]: m for m in _ATTRIBUTE.finditer(content, offset, tag.end())}
    fps_attr = attrs.get(b'maxFrameRate')
    if fps_attr is None or fps_attr[3] != b'30':
        raise ValueError(f'Expected H264 maxFrameRate="30" in {PROFILE_PATH}')

    start, end = fps_attr.span(3)
    patched = content[:start] + b'60' + content[end:]

    verified = ET.fromstring(patched)
    h264 = verified.find('VideoEncoderCap[@name="h264"]')
    if (h264 is None or h264.get('maxFrameWidth') != '3840' or h264.get('maxFrameHeight') != '2160'
            or h264.get('maxBitRate') != '50000000' or h264.get('maxFrameRate') != '60'):
        raise ValueError('Unexpected H264 caps after r40 60fps patch')
    if verified.find('CamcorderProfiles[@cameraId="0"]/EncoderProfile[@quality="2160p"]') is None:
        raise ValueError('Lost 2160p profile after r40 60fps patch')
    return patched

PROFILE_PATCHED_SHA256 = '0a5e8dbfdefff21a87231be8ee3408c5f2420ce1bb1896b37117e78424461f3b'
