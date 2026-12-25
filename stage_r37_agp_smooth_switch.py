"""Lift the smooth display mode switch into libagp's dynamic FPS sibling scan."""

from hashlib import sha256
from xml.etree import ElementTree as ET

from stage_r36_agp_game_fps import AGP_PATH, AGP_PATCHED_SHA256 as AGP_SHA256

AGP_PATCHED_SHA256 = '01b9457fa753a5948a9562321d071e89841d08995652d1c54af0ccaeaee0c1eb'

_DYNAMIC = 'Params[@name="dynamic_fps_config"]'
_DELAY = 'Param[@name="launcher_to_app_change_frep_delay_config"]'
_SWITCH = 'Param[@name="support_smooth_display_mode_change_switch"]'

_DELAY_START = b'    <Param name="launcher_to_app_change_frep_delay_config" value="1">\n'
_BLUR = b'    <Param name="support_stageLayer_blurSkip_switch" value="1"/>\n'
_SMOOTH = b'    <Param name="support_smooth_display_mode_change_switch" value="1" frame="0"/>\n'
_DELAY_END = b'      <config_param name="app_back_launcher" value="400" />\n    </Param>\n'
_BEFORE = _DELAY_START + _BLUR + _SMOOTH + _DELAY_END
_AFTER = _SMOOTH + _DELAY_START + _BLUR + _DELAY_END


def patch_smooth_switch(content: bytes) -> bytes:
    """Move the pinned switch line immediately before its launcher delay parent."""
    digest = sha256(content).hexdigest()
    if digest != AGP_SHA256:
        raise ValueError(f'r36 {AGP_PATH} SHA-256 {digest} does not match {AGP_SHA256}')
    if content.count(_BEFORE) != 1 or b'\n' + _BEFORE not in content:
        raise ValueError('Expected exactly one pinned launcher delay block')

    # libagp scans Param siblings with NextSiblingElement at 0x238914 and
    # recognizes the switch at 0x2398bc. The delay handler reads config_param.
    candidate = content.replace(_BEFORE, _AFTER, 1)
    try:
        root = ET.fromstring(content)
        patched = ET.fromstring(candidate)
    except ET.ParseError as error:
        raise ValueError(f'Malformed AGP XML: {error}') from error

    dynamic = root.findall(_DYNAMIC)
    if root.tag != 'Config' or len(dynamic) != 1:
        raise ValueError('Expected one dynamic_fps_config block in Config')
    delays = dynamic[0].findall(_DELAY)
    if len(delays) != 1 or delays[0].find(_SWITCH) is None:
        raise ValueError('Expected the smooth switch inside the launcher delay in dynamic_fps_config')

    patched_dynamic = patched.find(_DYNAMIC)
    switches = patched_dynamic.findall(_SWITCH)
    delay = patched_dynamic.find(_DELAY)
    siblings = list(patched_dynamic)
    if (delay.find(_SWITCH) is not None
            or not any(left in switches and right is delay for left, right in zip(siblings, siblings[1:]))):
        raise ValueError('Expected the smooth switch immediately before the launcher delay in dynamic_fps_config')

    digest = sha256(candidate).hexdigest()
    if digest != AGP_PATCHED_SHA256:
        raise ValueError(f'r37 {AGP_PATH} SHA-256 {digest} does not match {AGP_PATCHED_SHA256}')
    return candidate
