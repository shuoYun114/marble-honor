from hashlib import sha256
import unittest
from r63_regression import FIXTURES, historical_version
import marble_honor276 as honor


class HonorTrial(unittest.TestCase):
    def test_baseline(self):
        self.assertEqual(historical_version(before_honor=True), 'r63-marble-repair276')

    def test_exact_inputs_and_outputs(self):
        root = FIXTURES / 'honor276'
        for path, pin in honor.PINS.items():
            with self.subTest(path=path):
                original = (root / path).read_bytes()
                with self.assertRaises(ValueError):
                    honor.patch(path, original + b'\n')
                patched = honor.patch(path, original)
                self.assertEqual(sha256(patched).hexdigest(), pin)
                if path == honor.CAPE:
                    powerkey = [s for s in original.splitlines() if b'powerkey_input_boost' in s]
                    self.assertEqual(len(powerkey), 2)
                    self.assertTrue(all(s in patched.splitlines() for s in powerkey))
                    self.assertIn(b'echo 100 > /proc/sys/walt/input_boost/input_boost_ms', patched)
                elif path == honor.LATE:
                    self.assertIn(b'getprop ro.product.vendor.device', patched)
                else:
                    self.assertIn(b'mkdir /dev/cpuset/game ', patched)
