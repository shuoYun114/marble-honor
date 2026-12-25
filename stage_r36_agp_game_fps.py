"""Remove unsupported sgame refresh entries from the pinned marble AGP XML."""

from hashlib import sha256
from xml.etree import ElementTree as ET

from stage_r25_panel_limit import AGP_PATH

AGP_SHA256 = '0631c4575af98fc6b8242cdb2b53a063190c2e7ab913d2536931c0e25f8b1113'
AGP_PATCHED_SHA256 = 'cda50b7e4e04ed2894566ee6885a70442a786fe13fa4c5c790cfeb3fe3e42c2d'

FAKE_MAP = b'''    <Param name="game_fake_smemc_fps_map">
        <pkg name="com.tencent.tmgp.sgame" originFps="185" fakeFps="144"/>
    </Param>
'''
LIMIT_SCHEME = b'''        <Param name="limitfpsforscreen_scheme_switch" value="1" args="146">
            <SceneKey>
                <GameSettingFps>144</GameSettingFps>
                <SurperFrameStatus>0</SurperFrameStatus>
            </SceneKey>
            <SceneKey>
                <GameSettingFps>144</GameSettingFps>
                <SurperFrameStatus>1</SurperFrameStatus>
                <ScreenRecordStatus>1</ScreenRecordStatus>
            </SceneKey>
        </Param>
'''
REPLAY = b'''        <Param name="sgamereplay_closexsync_scheme_switch" value="1" args="">
            <SceneKey>
                <TargetFps>60,90,120,144</TargetFps>
                <GameSdkScene>8</GameSdkScene>
            </SceneKey>
        </Param>
'''


def patch_game_fps(content: bytes) -> bytes:
    digest = sha256(content).hexdigest()
    if digest != AGP_SHA256:
        raise ValueError(f'r25 {AGP_PATH} SHA-256 {digest} does not match {AGP_SHA256}')
    if content.count(FAKE_MAP) != 1 or content.count(LIMIT_SCHEME + REPLAY) != 1:
        raise ValueError('Expected the pinned sgame SMEMC map and adjacent limit/replay rules')
    root = ET.fromstring(content)
    games = root.findall('.//Game[@name="com.tencent.tmgp.sgame"]')
    target = [game for game in games if game.find('Param[@name="sgamereplay_closexsync_scheme_switch"]') is not None]
    if len(target) != 1 or target[0].find('Param[@name="limitfpsforscreen_scheme_switch"]') is None:
        raise ValueError('Expected limits and replay in the same sgame configuration')
    candidate = content.replace(FAKE_MAP, b'').replace(LIMIT_SCHEME + REPLAY, REPLAY.replace(b',144', b''))
    digest = sha256(candidate).hexdigest()
    if digest != AGP_PATCHED_SHA256:
        raise ValueError(f'r36 {AGP_PATH} SHA-256 {digest} does not match {AGP_PATCHED_SHA256}')
    ET.fromstring(candidate)
    return candidate
