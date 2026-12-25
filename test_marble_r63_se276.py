import subprocess
import unittest
from unittest.mock import Mock
from zipfile import ZipFile

from marble_image import Image
import marble_se276 as se
import marble_r65 as r64
import marble_r64 as legacy


class XiaomiSE(unittest.TestCase):
    def test_matching_factory_host(self):
        se.check_host(r64.OUT / r64.NAME)
        self.assertEqual(se.identify(Image(r64.OUT / r64.NAME)), 'r63-marble-mi-se276')
        original = Mock()
        original.dump.return_value = (legacy.ASSETS/'fixtures/se276/HonorSmartcardService.apk').read_bytes()
        self.assertEqual(se.identify(original), 'r63-marble-perf276')
        original.dump.assert_called_once_with(se.SERVICE)

    def test_factory_manifest_and_dex(self):
        xml = subprocess.check_output(['aapt', 'dump', 'xmltree', se.APK, 'AndroidManifest.xml'], text=True)
        for token in ('package="com.android.se"', '"android.uid.se"', '"com.miui.permission.ACCESS_ESE"',
                      '"android.se.omapi.ISecureElementService"'):
            self.assertIn(token, xml)
        with ZipFile(se.APK) as apk:
            self.assertIn(b'894069bcfe4f35ceb2088278ddf87c83adee8014', apk.read('classes.dex'))

    def test_stale_or_modified_service(self):
        image = Mock()
        image.dump.return_value = se.APK.read_bytes()
        image.children.return_value = {'.', '..', 'SmartcardService.apk', 'oat'}
        with self.assertRaises(ValueError):
            se.identify(image)
        image.children.return_value.remove('oat')
        self.assertEqual(se.identify(image), 'r63-marble-mi-se276')
        image.dump.return_value += b'x'
        with self.assertRaises(ValueError):
            se.identify(image)

    def test_trial_framework(self):
        from check_marble_se_api import check
        check(r64.OUT / r64.NAME)

    def test_live_identification(self):
        from unittest.mock import patch
        from check_marble_276 import live, RELEASE
        import marble_idle276 as idle
        import marble_honor276 as honor
        import marble_repair276 as repair
        from marble_perf276 import EARLY, TARGET
        with patch('subprocess.check_output') as read, patch('subprocess.run') as collect:
            for service in (se.HONOR, se.XIAOMI_SE):
                read.side_effect = [RELEASE, f'{service}  se.apk\n{TARGET[EARLY]}  setup.sh\n{idle.SOURCE}  refresh.sh']
                live(5041, 'test')
            self.assertEqual(collect.call_count, 2)
            read.side_effect = [RELEASE, f'{se.HONOR}  se.apk\nold  setup.sh\n{idle.SOURCE}  refresh.sh']
            with self.assertRaises(ValueError):
                live(5041, 'test')
            self.assertEqual(collect.call_count, 2)
            read.side_effect = [RELEASE, f'{se.HONOR}  se.apk\n{TARGET[EARLY]}  setup.sh\n{idle.TARGET}  refresh.sh']
            with self.assertRaises(ValueError):
                live(5041, 'test')
            self.assertEqual(collect.call_count, 2)
            read.side_effect = [RELEASE, f'{se.XIAOMI_SE}  se.apk\n{TARGET[EARLY]}  setup.sh\n{idle.TARGET}  refresh.sh']
            live(5041, 'test')
            self.assertEqual(collect.call_count, 3)
            initial = f'{se.XIAOMI_SE}  se.apk\n{TARGET[EARLY]}  setup.sh\n{r64.PINS[idle.SCRIPT]}  refresh.sh'
            expected = {p: repair.PINS[p] for p in repair.FILES}
            expected.update({'vendor/' + p: pin for p, pin in honor.PINS.items()})
            expected.update(r64.PINS)
            expected['vendor/build.prop'] = r64.VENDOR['build.prop']
            from marble_about_r65 import PATH, TARGET as ABOUT
            expected['product/' + PATH] = ABOUT
            rows = ''.join(f'{pin}  /{path}\n' for path, pin in expected.items())
            read.side_effect = [RELEASE, initial, rows]
            live(5041, 'test')
            self.assertEqual(collect.call_count, 5)
