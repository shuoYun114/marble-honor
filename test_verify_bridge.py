"""Regression tests for the opt-in filesystem structure check."""

import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from verify_bridge import compare_structure, fingerprint, inventory


class VerifyBridgeTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.before = root / 'before'
        self.after = root / 'after'
        self.before.mkdir()
        self.after.mkdir()

    @staticmethod
    def make_groups(root, *groups):
        for first, *aliases in groups:
            original = root / first
            original.parent.mkdir(parents=True, exist_ok=True)
            original.write_bytes(b'file data')
            for name in aliases:
                alias = root / name
                alias.parent.mkdir(parents=True, exist_ok=True)
                os.link(original, alias)

    def test_matching_groups_ignore_inode_numbers_and_creation_order(self):
        self.make_groups(self.before, ('source', 'nested/alias'))
        self.make_groups(self.after, ('nested/alias', 'source'))
        self.assertNotEqual((self.before / 'source').stat().st_ino,
                            (self.after / 'source').stat().st_ino)
        self.assertEqual(compare_structure(self.before, self.after), [])

    def test_detects_split_and_merged_links_with_identical_fingerprints(self):
        self.make_groups(self.before, ('source', 'alias'), ('unrelated',))
        self.make_groups(self.after, ('source',), ('alias',), ('unrelated',))
        self.assertEqual(inventory(self.before), inventory(self.after))
        self.assertEqual(compare_structure(self.before, self.after), ['alias', 'source'])
        self.assertEqual(compare_structure(self.after, self.before), ['alias', 'source'])

    def test_detects_regrouped_links_with_equal_link_counts(self):
        self.make_groups(self.before, ('a', 'b'), ('c', 'd'))
        self.make_groups(self.after, ('a', 'c'), ('b', 'd'))
        self.assertEqual(compare_structure(self.before, self.after), ['a', 'b', 'c', 'd'])

    def test_compares_symlink_inodes_without_following_targets(self):
        for root in (self.before, self.after):
            (root / 'source').symlink_to('missing-target')
        os.link(self.before / 'source', self.before / 'alias', follow_symlinks=False)
        (self.after / 'alias').symlink_to('missing-target')
        self.assertEqual(compare_structure(self.before, self.after), ['alias', 'source'])

    def test_compares_character_and_block_device_major_and_minor(self):
        for root in (self.before, self.after):
            (root / 'node').touch()
        lstat = Path.lstat
        for kind in (stat.S_IFCHR, stat.S_IFBLK):
            for numbers, expected in (((1, 3), []), ((2, 3), ['node']), ((1, 5), ['node'])):
                with self.subTest(kind=kind, numbers=numbers):
                    def device_lstat(path):
                        if path.name != 'node':
                            return lstat(path)
                        major, minor = numbers if path.parent == self.after else (1, 3)
                        return SimpleNamespace(st_mode=kind | 0o600, st_nlink=1,
                                               st_rdev=os.makedev(major, minor))

                    with patch.object(Path, 'lstat', autospec=True, side_effect=device_lstat):
                        self.assertEqual(compare_structure(self.before, self.after), expected)

    def test_preserves_fingerprint_and_inventory_tuple_shapes(self):
        self.make_groups(self.before, ('source',))
        path = self.before / 'source'
        basic = fingerprint(path)
        full = fingerprint(path, full_metadata=True)
        self.assertEqual(len(basic), 5)
        self.assertEqual(full, basic + (path.stat().st_mtime_ns,))
        self.assertEqual(inventory(self.before)['source'], basic)
        self.assertEqual(inventory(self.before, full_metadata=True)['source'], full)


if __name__ == '__main__':
    unittest.main()
