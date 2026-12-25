"""Verify the r35 Dex2oatPerformance edit and its hash guards."""

from hashlib import sha256
import unittest
from unittest.mock import patch

import stage_r35_dex2oat as stage

CPU = b'''        {
          "Name": "JoinCgroup",
          "Params": {
            "Controller": "cpu",
            "Path": "dex2oat"
          }
        }'''
CPUSET = CPU.replace(b'"cpu"', b'"cpuset"')
PREFIX = b'''{
  "Profiles": [
    {
      "Name": "Dex2oatPerformance",
      "Actions": [
'''
SUFFIX = b'''
      ]
    },
    {
      "Name": "OtherProfile",
      "Actions": [
''' + CPUSET + b'''
      ]
    }
  ],

  "AggregateProfiles": [
    {"Name": "Dex2OatBootComplete", "Profiles": ["Dex2oatPerformance"]},
    {"Name": "Dex2OatBackground", "Profiles": ["Dex2oatPerformance"]}
  ]
}
'''
SOURCE = PREFIX + CPU + b',\n' + CPUSET + SUFFIX
EXPECTED = PREFIX + CPU + SUFFIX


class Dex2oatStageTest(unittest.TestCase):
    def test_removes_only_the_target_cpuset_action(self):
        self.assertEqual(stage.PROFILE_PATH, 'system/etc/task_profiles.json')
        with patch.multiple(stage, PROFILE_SHA256=sha256(SOURCE).hexdigest(),
                            PROFILE_PATCHED_SHA256=sha256(EXPECTED).hexdigest()):
            self.assertEqual(stage.patch_profiles(SOURCE), EXPECTED)

    def test_rejects_unpinned_input(self):
        with self.assertRaisesRegex(ValueError, 'task_profiles.json SHA-256'):
            stage.patch_profiles(SOURCE)

    def test_rejects_a_missing_or_misplaced_cpuset_action_even_if_repinned(self):
        for source in (EXPECTED, SOURCE.replace(b'"Dex2oatPerformance"', b'"OtherName"', 1)):
            with self.subTest(source=source), patch.object(stage, 'PROFILE_SHA256', sha256(source).hexdigest()):
                with self.assertRaisesRegex(ValueError, 'Expected one Dex2oatPerformance block'):
                    stage.patch_profiles(source)

    def test_rejects_a_mismatched_output_hash(self):
        with patch.multiple(stage, PROFILE_SHA256=sha256(SOURCE).hexdigest(),
                            PROFILE_PATCHED_SHA256=sha256(EXPECTED + b'\n').hexdigest()):
            with self.assertRaisesRegex(ValueError, 'r35 .* SHA-256'):
                stage.patch_profiles(SOURCE)


if __name__ == '__main__':
    unittest.main()
