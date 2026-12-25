"""缺失报告仅可用已经钉死的副本，存在但损坏的报告必须拒绝。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import archived_dsu
import build_dsu
import inspect_dsu_inputs as inspect


class HistoricalTests(TestCase):
    def test_missing_and_corrupt_published_report(self):
        inputs = archived_dsu.r45_inputs()
        pin = build_dsu.R45_PUBLISHED_REPORT_SHA256
        with TemporaryDirectory() as tmp, patch.object(build_dsu, 'ROOT', Path(tmp)):
            path = Path(tmp) / 'DSU' / Path(inputs[2]).with_suffix('.verification.json')
            path.parent.mkdir()
            self.assertEqual(build_dsu.r46_baseline(), inputs)
            with self.assertRaises(ValueError):
                build_dsu.verify_published_baseline((*inputs[:2], 'other.zip'), 'r45', pin)
            with self.assertRaises(FileNotFoundError):
                build_dsu.verify_published_baseline(inputs, 'r50-tree', pin)
            path.symlink_to('absent')
            with self.assertRaises(FileNotFoundError):
                build_dsu.verify_published_baseline(inputs, 'r45', pin)
            path.unlink()
            path.write_bytes(archived_dsu.published_report('r45')+b' ')
            with self.assertRaises(ValueError):
                build_dsu.verify_published_baseline(inputs, 'r45', pin)

    def test_r16_only_absent(self):
        with TemporaryDirectory() as tmp, patch.object(inspect,'ROOT',Path(tmp)), \
                patch('archived_r16.r16_entries', return_value={'entries': {}}) as recover:
            path = Path(tmp) / inspect.R16_REPORT
            path.parent.mkdir()
            self.assertEqual(inspect.load_json(inspect.R16_REPORT), {'entries':{}})
            with self.assertRaises(FileNotFoundError):
                inspect.load_json('DSU/other.json')
            path.write_text('broken')
            with self.assertRaises(ValueError):
                inspect.load_json(inspect.R16_REPORT)
            recover.assert_called_once_with()
