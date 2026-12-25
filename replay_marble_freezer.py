"""Replay the original tests with the two missing services.jar inputs, without creating any DSU."""
from pathlib import Path
import unittest
from unittest.mock import patch

import r46_avatar
import r47_avatar
import marble_avatar
import marble_freezer_recovery
import marble_freezer_serial as serial
import marble_light_queue
from r47_sim import metadata
from stage_r45_system import _check_source
from stage_r52_system import NEW_TREE
import test_marble_freezer_serial as queue
import test_marble_freezer_toggle as toggle
import test_marble_freezer_recovery as recovery
import test_marble_freezer_commit as commit


def main():
    source = (Path(__file__).parent / 'work/dsu/r46-avatar/services.jar').read_bytes()
    _check_source(source, r46_avatar.TARGET, 'r46 services.jar')
    r52 = marble_avatar.patch(r47_avatar.patch(source))
    r57 = marble_light_queue.patch(marble_freezer_recovery.patch(r52))
    inputs = {}
    for image, jar, pin in ((toggle.IMAGE, r52, NEW_TREE), (queue.IMAGE, r57, serial.TREE_SOURCE)):
        tree = metadata(jar)
        _check_source(tree, pin, serial.TREE)
        inputs[image, serial.PATH] = jar
        inputs[image, serial.TREE] = tree
        print(image.parent.name, 'verified services.jar and metadata')

    def read(image, path):
        return inputs[image, path]

    with patch.object(queue, 'read', read), patch.object(toggle, 'read', read), patch.object(recovery, 'read', read):
        tests = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromModule(module)
                                   for module in (toggle, recovery, queue, commit))
        return unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful()


if __name__ == '__main__':
    raise SystemExit(0 if main() else 1)
