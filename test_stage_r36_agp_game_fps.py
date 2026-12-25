"""Check the byte-exact r36 edits and game scoping against the shipped layout."""

from hashlib import sha256
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import stage_r36_agp_game_fps as stage
from stage_r25_panel_limit import AGP_SOURCE, patch_panel_limit

_GAME_START = b'    <Game name="com.tencent.tmgp.sgame">\n'
_GAME_END = b'    </Game>\n'
_SOURCE = b'<Config>\n' + stage.FAKE_MAP + _GAME_START + stage.LIMIT_SCHEME + stage.REPLAY + _GAME_END + b'</Config>\n'
_EXPECTED = b'<Config>\n' + _GAME_START + stage.REPLAY.replace(b',144', b'') + _GAME_END + b'</Config>\n'


class GameFpsPatchTest(unittest.TestCase):
    def test_exact_edits(self):
        with patch.multiple(stage, AGP_SHA256=sha256(_SOURCE).hexdigest(),
                            AGP_PATCHED_SHA256=sha256(_EXPECTED).hexdigest()):
            self.assertEqual(stage.patch_game_fps(_SOURCE), _EXPECTED)

    def test_rejects_duplicate_rules_or_another_game_even_if_repinned(self):
        cases = (
            (_SOURCE.replace(stage.FAKE_MAP, stage.FAKE_MAP * 2), 'pinned sgame'),
            (_SOURCE.replace(_GAME_START, _GAME_START.replace(b'sgame', b'other')), 'same sgame configuration'),
        )
        for source, error in cases:
            with self.subTest(error=error), patch.object(stage, 'AGP_SHA256', sha256(source).hexdigest()):
                with self.assertRaisesRegex(ValueError, error):
                    stage.patch_game_fps(source)

    def test_shipped_xml(self):
        if not AGP_SOURCE.is_file():
            self.skipTest('r18 AGP fixture is unavailable')
        source = patch_panel_limit(AGP_SOURCE.read_bytes())
        candidate = stage.patch_game_fps(source)
        self.assertEqual(sha256(candidate).hexdigest(), stage.AGP_PATCHED_SHA256)
        game = next(game for game in ET.fromstring(candidate).findall('.//Game[@name="com.tencent.tmgp.sgame"]')
                    if game.find('Param[@name="sgamereplay_closexsync_scheme_switch"]') is not None)
        self.assertIsNone(game.find('Param[@name="limitfpsforscreen_scheme_switch"]'))
        self.assertEqual(game.findtext('Param[@name="sgamereplay_closexsync_scheme_switch"]/SceneKey/TargetFps'),
                         '60,90,120')


if __name__ == '__main__':
    unittest.main()
