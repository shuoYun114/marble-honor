"""Reproduce the ten version inputs of each missing r46–50 image in memory."""
from pathlib import Path
import unittest
from unittest.mock import patch

import inspect_marble_version as version
from marble_image import Image
import r46_avatar
from r47_sim import META, metadata
import stage_r46_system
import stage_r47_system
import stage_r48_system
import stage_r49_system
import stage_r50_system
from stage_r45_system import _check_source


class VersionReplay(unittest.TestCase):
    def test_published_inputs(self):
        root = Path(__file__).parent / 'work/dsu'
        source = Image(root / 'r45/system.img')
        files = {path: source.dump(path) for path in version.FILES}
        for release, stage in (('r46-compat', stage_r46_system), ('r47-window', stage_r47_system),
                               ('r48-blur', stage_r48_system), ('r49-sim', stage_r49_system),
                               ('r50-tree', stage_r50_system)):
            transforms, pins = stage.system_plan(release)
            for path, transform in transforms.items():
                if path not in files:
                    continue
                if release == 'r46-compat' and path == r46_avatar.PATH:
                    files[path] = (root / 'r46-avatar/services.jar').read_bytes()
                elif path.endswith(META):
                    # The historic patchers read the JAR from the missing image.
                    files[path] = metadata(files[path.removesuffix(META)])
                else:
                    files[path] = transform(files[path])
                _check_source(files[path], pins[path], path)
            with self.subTest(release=release), patch.object(Image, 'dump', side_effect=files.__getitem__) as read:
                self.assertEqual(version.identify(source.path), release)
                self.assertEqual([call.args[0] for call in read.call_args_list], list(version.FILES))
