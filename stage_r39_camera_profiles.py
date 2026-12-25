"""Restore the rear 4K recording profile in the pinned ODM media settings."""

from hashlib import sha256
import re
from xml.etree import ElementTree as ET
from xml.parsers import expat

PROFILE_PATH = 'etc/media_profiles_V1_0.xml'
PROFILE_SHA256 = 'baad2c3bd059854b1af8930a42ec218bd11a705cafc5053184ab702e93d422f7'
PROFILE_PATCHED_SHA256 = 'd6dd0ca5a8c2f09125710a10459a5f8fed4f0a11edaf1b355437cbaa7aae7a3e'

_UKEE_2160P = b'''<EncoderProfile quality="2160p" fileFormat="mp4" duration="30">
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
_MIN_CAPS = {b'maxFrameWidth': 3840, b'maxFrameHeight': 2160, b'maxBitRate': 50000000}
_PROFILE_END = re.compile(rb'</EncoderProfile\s*>')
_CAP_TAG = re.compile(rb'''<VideoEncoderCap(?:[^<>"']|"[^"]*"|'[^']*')*>''')
_ATTRIBUTE = re.compile(rb'''\s+([^\s=]+)\s*=\s*(["'])(.*?)\2''', re.DOTALL)


def _profile_offsets(content: bytes):
    # The XML tree selects elements while Expat locates their original bytes.
    tree = ET.TreeBuilder()
    parser = expat.ParserCreate(namespace_separator='}')
    starts, ends = {}, {}

    def start(tag, attrs):
        starts[tree.start(tag, attrs)] = parser.CurrentByteIndex

    def end(tag):
        ends[tree.end(tag)] = parser.CurrentByteIndex

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    try:
        parser.Parse(content, True)
    except expat.ExpatError as error:
        raise ValueError(f'Malformed XML in {PROFILE_PATH}: {error}') from error
    return tree.close(), starts, ends


def _cap_edits(content: bytes, offset: int) -> list[tuple[int, int, bytes]]:
    tag = _CAP_TAG.match(content, offset)
    if tag is None:
        raise ValueError(f'Cannot locate the H264 encoder cap in {PROFILE_PATH}')
    attrs = {attr[1]: attr for attr in _ATTRIBUTE.finditer(content, offset, tag.end())}
    edits = []
    for name, minimum in _MIN_CAPS.items():
        attr = attrs.get(name)
        if attr is None or not attr[3].isdigit():
            raise ValueError(f'Expected a numeric H264 {name.decode()} in {PROFILE_PATH}')
        if int(attr[3]) < minimum:
            edits.append((*attr.span(3), str(minimum).encode()))
    return edits


def patch_profiles(content: bytes) -> bytes:
    """Insert the donor 2160p profile and raise the limits needed to encode it."""
    digest = sha256(content).hexdigest()
    if digest != PROFILE_SHA256:
        raise ValueError(f'{PROFILE_PATH} SHA-256 {digest} does not match {PROFILE_SHA256}')

    root, starts, ends = _profile_offsets(content)
    cameras = root.findall('CamcorderProfiles[@cameraId="0"]')
    if root.tag != 'MediaSettings' or len(cameras) != 1:
        raise ValueError(f'Expected one camera 0 CamcorderProfiles in {PROFILE_PATH}')
    camera = cameras[0]
    anchors = camera.findall('EncoderProfile[@quality="1080p"]')
    if len(anchors) != 1 or camera.find('EncoderProfile[@quality="2160p"]') is not None:
        raise ValueError(f'Expected one 1080p profile and no 2160p profile for camera 0 in {PROFILE_PATH}')
    anchor = anchors[0]
    videos = anchor.findall('Video')
    mode = {'width': '1920', 'height': '1080', 'frameRate': '30'}
    if len(videos) != 1 or any(videos[0].get(key) != value for key, value in mode.items()):
        raise ValueError(f'Expected camera 0 to have a 1920x1080 30 FPS profile in {PROFILE_PATH}')
    caps = root.findall('VideoEncoderCap[@name="h264"]')
    if len(caps) != 1 or caps[0].get('enabled') != 'true':
        raise ValueError(f'Expected one enabled H264 encoder cap in {PROFILE_PATH}')

    start, end = starts[anchor], ends[anchor]
    close = _PROFILE_END.match(content, end)
    if close is None:
        raise ValueError(f'Cannot locate the end of the camera 0 1080p profile in {PROFILE_PATH}')
    line_start = content.rfind(b'\n', 0, start) + 1
    newline = b'\r\n' if content[line_start - 2:line_start] == b'\r\n' else b'\n'
    indent = content[line_start:start]
    if indent.strip():
        indent = b''
    profile = newline + newline.join(indent + line for line in _UKEE_2160P.splitlines())

    edits = _cap_edits(content, starts[caps[0]])
    edits.append((close.end(), close.end(), profile))
    patched = content
    for start, end, replacement in sorted(edits, reverse=True):
        patched = patched[:start] + replacement + patched[end:]

    digest = sha256(patched).hexdigest()
    if digest != PROFILE_PATCHED_SHA256:
        raise ValueError(f'r39 {PROFILE_PATH} SHA-256 {digest} does not match {PROFILE_PATCHED_SHA256}')
    return patched
