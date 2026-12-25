"""Exercise r32 staging checks without a project signing key."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from build_refresh_apk import PAIR_CERT_SHA256
from stage_r32_refresh_replay import ABOUT_PATH, REFRESH_PATH, verify_signed_payloads


class RefreshReplayStagingTest(unittest.TestCase):
    def setUp(self):
        sdk = Path(self.enterContext(TemporaryDirectory()))
        self.signer = sdk / 'build-tools/36.0.0/lib/apksigner.jar'
        self.signer.parent.mkdir(parents=True)
        self.signer.touch()
        self.enterContext(patch.dict(os.environ, {'ANDROID_SDK_ROOT': str(sdk)}))
        self.payloads = {REFRESH_PATH: b'refresh APK', ABOUT_PATH: b'About APK'}

    def test_checks_both_exact_payloads_using_project_cert(self):
        checked = {}

        def inspect(args, **kwargs):
            self.assertEqual(args[3], str(self.signer))
            apk = Path(args[-1])
            checked[apk.name] = apk.read_bytes()
            return f'Signer #1 certificate SHA-256 digest: {PAIR_CERT_SHA256}\n'

        with patch('build_refresh_apk.subprocess.check_output', side_effect=inspect):
            verify_signed_payloads(self.payloads)
        self.assertEqual(checked, {Path(name).name: payload for name, payload in self.payloads.items()})

    def test_rejects_wrong_about_certificate(self):
        certs = (PAIR_CERT_SHA256, '0' * 64)
        outputs = [f'Signer #1 certificate SHA-256 digest: {cert}\n' for cert in certs]
        with patch('build_refresh_apk.subprocess.check_output', side_effect=outputs):
            with self.assertRaisesRegex(ValueError, 'MarblePortAbout.apk must retain'):
                verify_signed_payloads(self.payloads)


if __name__ == '__main__':
    unittest.main()
