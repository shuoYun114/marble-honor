"""Exercise the offline r21 Dolby stage against the actual r16 reference."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import stage_r21_dolby as stage


class DolbyStageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = stage.DOLBY_SOURCE.read_bytes()

    def test_exact_changes_on_pinned_reference(self):
        self.assertEqual(sha256(self.source).hexdigest(), stage.DOLBY_SHA256)
        candidate = stage.patch_audio_effects(self.source)
        lines = self.source.splitlines(keepends=True)
        lines.remove(b'        <effect name="dap" library="dap" uuid="9d4921da-8225-4f29-aefa-39537a04bcaa"/>\n')
        music = lines.index(b'        <stream type="music">\n')
        self.assertEqual(lines[music + 1], b'            \n')
        lines[music + 1] = b'            <apply effect="dap_mod"/>\n'
        self.assertEqual(candidate, b''.join(lines))

        libraries, effects, postprocess, preprocess = ET.fromstring(candidate)
        self.assertEqual(libraries.find(f'{stage.NS}library[@name="dap"]').get('path'), 'libhwdap.so')
        self.assertEqual(libraries.find(f'{stage.NS}library[@name="dap_mod"]').get('path'), 'libswdap.so')
        registration, = [node for node in effects.iter() if node.get('uuid') == stage.DAP_UUID]
        self.assertEqual(registration.get('name'), 'dap_mod')
        self.assertEqual(registration.get('library'), 'dap_mod')
        self.assertEqual([(stream.get('type'), node.get('effect')) for stream in postprocess for node in stream],
                         [('music', 'dap_mod')])
        self.assertEqual(ET.tostring(preprocess), ET.tostring(ET.fromstring(self.source)[3]))

    def test_rejects_unpinned_malformed_and_second_patch(self):
        for content in (self.source + b'\n', b'<audio_effects_conf>', stage.patch_audio_effects(self.source)):
            with self.subTest(digest=sha256(content).hexdigest()), self.assertRaisesRegex(ValueError, 'SHA-256'):
                stage.patch_audio_effects(content)

        malformed = self.source.rsplit(b'</audio_effects_conf>', 1)[0]
        with patch.object(stage, 'DOLBY_SHA256', sha256(malformed).hexdigest()):
            with self.assertRaisesRegex(ValueError, 'Malformed Dolby XML'):
                stage.patch_audio_effects(malformed)

    def test_structural_guards_reject_ambiguous_or_occupied_targets(self):
        cases = (
            (self.source.replace(b'    <effects>', b'    <effects>\n    </effects>\n    <effects>'), 'one effects'),
            (self.source.replace(stage.HARDWARE_LINE, stage.HARDWARE_LINE + stage.HARDWARE_LINE[1:]),
             'exactly one hardware duplicate'),
            (self.source.replace(stage.MUSIC_EMPTY, stage.MUSIC_EMPTY + stage.MUSIC_EMPTY[1:]),
             'one music stream'),
            (self.source.replace(stage.MUSIC_EMPTY, stage.MUSIC_APPLY), 'stream to be empty'),
            (self.source.replace(stage.HARDWARE_LINE, stage.HARDWARE_LINE + b'<!--' + stage.HARDWARE_LINE + b'-->'),
             'unique byte anchors'),
        )
        for content, message in cases:
            # Keep these checks independent of the production digest guard.
            with self.subTest(message=message), patch.object(stage, 'DOLBY_SHA256', sha256(content).hexdigest()):
                with self.assertRaisesRegex(ValueError, message):
                    stage.patch_audio_effects(content)

    def test_cli_publishes_candidate_and_keeps_it_on_invalid_input(self):
        with TemporaryDirectory() as temp:
            output = Path(temp) / 'r21' / 'audio_effects.xml'
            command = [sys.executable, '-B', stage.__file__, '--output', str(output)]
            result = subprocess.run(command, check=True, capture_output=True, text=True)
            candidate = output.read_bytes()
            self.assertEqual(candidate, stage.patch_audio_effects(self.source))
            self.assertEqual(json.loads(result.stdout), {'output': str(output), 'input_sha256': stage.DOLBY_SHA256,
                                                        'sha256': sha256(candidate).hexdigest()})

            invalid = Path(temp) / 'invalid.xml'
            invalid.write_bytes(b'<invalid>')
            result = subprocess.run([*command, '--input', str(invalid)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn('SHA-256', result.stderr)
            self.assertEqual(output.read_bytes(), candidate)
            self.assertEqual(stage.DOLBY_SOURCE.read_bytes(), self.source)


if __name__ == '__main__':
    unittest.main()
