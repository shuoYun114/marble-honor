"""Exercise the r22 boot snapshot against the pinned r21 vendor init RC."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import stage_r22_cpuset as stage

BOOT = b'on property:sys.boot_completed=1\n'
ANCHOR = b'    write /dev/cpuset/h-background/cpus 0-6\n'
SNAPSHOT = (
    b'    # Boot snapshot. Later asynchronous policy may update these masks.\n'
    b'    copy /dev/cpuset/foreground/cpus /dev/cpuset/high-fg/cpus\n'
    b'    copy /dev/cpuset/foreground/cpus /dev/cpuset/low-fg/cpus\n'
    b'    copy /dev/cpuset/background/cpus /dev/cpuset/low-bg/cpus\n'
)


class CpusetStageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        a33 = stage.WORK / 'scheduling-reference/a33-vendor/etc/init/init.oddo.rc'
        cls.fixture = stage.INIT_SOURCE
        if a33.is_file() and sha256(a33.read_bytes()).hexdigest() == stage.INIT_SHA256:
            cls.fixture = a33
        cls.source = cls.fixture.read_bytes()

    def test_exact_boot_complete_placement_on_pinned_reference(self):
        self.assertEqual(sha256(self.source).hexdigest(),
                         'b979b81c384f3240d3bfc9e133a040cbc73a95ce1def526a7d41a1699a5e74d7')
        self.assertEqual(self.source.count(ANCHOR), 1)
        candidate = stage.patch_init(self.source)
        before, after = self.source.split(ANCHOR)
        self.assertEqual(candidate, before + ANCHOR + SNAPSHOT + after)

        boot_action = before.rsplit(b'\non ', 1)[1]
        self.assertTrue(boot_action.startswith(BOOT.removeprefix(b'on ')))
        self.assertIn(b'    write /dev/cpuset/foreground/cpus 1-7\n', boot_action)
        self.assertIn(b'    write /dev/cpuset/background/cpus 1-3\n', boot_action)
        self.assertTrue(after.startswith(b'    exec_background u:r:init:s0 root shell -- '
                                         b'/vendor/bin/init.oddo.sh "bootc"\n'))

    def test_rejects_unpinned_input_and_second_patch(self):
        candidate = stage.patch_init(self.source)
        for content in (self.source + b'\n', candidate):
            with self.subTest(digest=sha256(content).hexdigest()), self.assertRaisesRegex(ValueError, 'SHA-256'):
                stage.patch_init(content)
        with patch.object(stage, 'INIT_SHA256', sha256(candidate).hexdigest()):
            with self.assertRaisesRegex(ValueError, 'Competing cpuset write.*high-fg/cpus'):
                stage.patch_init(candidate)

    def test_rejects_ambiguous_or_misplaced_anchor(self):
        conditional = BOOT.rstrip() + b' && property:example=1\n'
        cases = {
            'missing': BOOT,
            'commented': BOOT + b'# ' + ANCHOR,
            'wrong trigger': BOOT + b'on boot\n' + ANCHOR,
            'conditional trigger': conditional + ANCHOR,
            'continued conditional trigger': conditional.replace(b' &&', b' \\\n    &&') + ANCHOR,
            'service section': BOOT + b'service example /vendor/bin/example\n' + ANCHOR,
            'continued anchor': BOOT + ANCHOR.replace(b' 0-6', b' \\\n    0-6'),
            'duplicate anchor in boot action': BOOT + ANCHOR * 2,
            'duplicate anchor elsewhere': BOOT + ANCHOR + conditional + ANCHOR,
            'duplicate boot action': BOOT + ANCHOR + BOOT,
        }
        for scenario, content in cases.items():
            with self.subTest(scenario=scenario), patch.object(stage, 'INIT_SHA256', sha256(content).hexdigest()):
                with self.assertRaisesRegex(ValueError, 'exactly one .* under the unconditional'):
                    stage.patch_init(content)

    def test_rejects_direct_competing_writes_in_other_actions(self):
        for command in (b'write /dev/cpuset/high-fg/cpus 0-7',
                        b'copy /dev/cpuset/top-app/cpus /dev/cpuset/low-fg/cpus',
                        b'copy /dev/cpuset/background/cpus \\\n    "/dev//cpuset/./low-bg/cpus"',
                        b'copy_per_line /dev/cpuset/background/cpus /dev/cpuset/low-bg/cpus'):
            content = BOOT + ANCHOR + b'on boot\n    ' + command + b'\n'
            with self.subTest(command=command), patch.object(stage, 'INIT_SHA256', sha256(content).hexdigest()):
                with self.assertRaisesRegex(ValueError, 'Competing cpuset write'):
                    stage.patch_init(content)

    def test_preserves_line_endings_and_allows_comments_and_reads(self):
        before = BOOT + ANCHOR
        after = (b'    # write /dev/cpuset/high-fg/cpus 0-7 \xff\n'
                 b'    copy /dev/cpuset/low-bg/cpus /dev/cpuset/audio/cpus\n')
        content = (before + after).replace(b'\n', b'\r\n')
        with patch.object(stage, 'INIT_SHA256', sha256(content).hexdigest()):
            self.assertEqual(stage.patch_init(content), (before + SNAPSHOT + after).replace(b'\n', b'\r\n'))

    def test_cli_stages_candidate_and_rejects_replacement_with_patched_input(self):
        with TemporaryDirectory() as temp:
            output = Path(temp) / 'r22' / 'init.oddo.rc'
            command = [sys.executable, '-B', stage.__file__, '--output', str(output)]
            result = subprocess.run([*command, '--input', str(self.fixture)], check=True,
                                    capture_output=True, text=True)
            candidate = output.read_bytes()
            self.assertEqual(candidate, stage.patch_init(self.source))
            self.assertEqual(json.loads(result.stdout), {'output': str(output), 'input_sha256': stage.INIT_SHA256,
                                                        'sha256': sha256(candidate).hexdigest()})

            patched_input = Path(temp) / 'patched.rc'
            patched_input.write_bytes(candidate)
            result = subprocess.run([*command, '--input', str(patched_input)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn('SHA-256', result.stderr)
            self.assertEqual(output.read_bytes(), candidate)
            self.assertEqual(self.fixture.read_bytes(), self.source)


if __name__ == '__main__':
    unittest.main()
