import unittest
from hashlib import sha256
from unittest.mock import patch

import stage_r24_camera_aux as stage


class CameraAuxTest(unittest.TestCase):
    def test_pinned_property_only_adds_donor_package(self):
        source = stage.PROP_SOURCE.read_bytes()
        output = stage.patch_aux_camera(source)
        self.assertEqual(output.replace(b',com.android.camera', b'', 1), source)
        self.assertEqual(output.count(b',com.android.camera'), 1)
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            stage.patch_aux_camera(output)

    def test_preserves_crlf_and_checks_ambiguous_lists(self):
        prop = b'ro.camera.aux.packagelist=com.hihonor.camera,android'
        source = b'# existing\r\n' + prop + b'\r\nother=value\r\n'
        with patch.object(stage, 'PROP_SHA256', sha256(source).hexdigest()):
            self.assertEqual(stage.patch_aux_camera(source), source.replace(prop, prop + b',com.android.camera'))
        for data in (prop + b'\n' + prop, prop + b',android', prop + b',', prop + b',com.android.camera'):
            with self.subTest(data=data), patch.object(stage, 'PROP_SHA256', sha256(data).hexdigest()):
                with self.assertRaises(ValueError):
                    stage.patch_aux_camera(data)
