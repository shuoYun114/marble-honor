from hashlib import sha256
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from marble_panel_r63 import CLEAN_MODULE_PINS, PANEL_ONLY, check_no_panel
from test_marble_r63_hook import _dex_from_apk


class CleanRelease(TestCase):
    def test_archive_inputs(self):
        self.assertEqual(set(CLEAN_MODULE_PINS), {
            'system/framework/marblehook/gallery-compat.apk',
            'system/etc/marblehook/modules.d/gallery-compat.json',
            'system/framework/marblehook/marblehook-core.dex',
            'system/priv-app/MarbleHookSettings/MarbleHookSettings.apk',
        })
        for key, expected in CLEAN_MODULE_PINS.items():
            name = Path(key).name
            folder = 'marble-systemhook-r63' if name == 'MarbleHookSettings.apk' else 'marble-modules-r63'
            self.assertEqual(sha256((Path(__file__).parent / folder / name).read_bytes()).hexdigest(), expected)

    def test_reject_either_leftover(self):
        image = Mock()
        image.children.return_value = {'.', '..'}
        check_no_panel(image)
        for path in PANEL_ONLY:
            image.children.return_value = {'.', '..', Path(path).name}
            with self.assertRaises(ValueError):
                check_no_panel(image)

    def test_settings(self):
        dex, = _dex_from_apk(Path(__file__).parent / 'marble-systemhook-r63/MarbleHookSettings.apk')
        for symbol in ('getInstalledApplications', 'xposedscope', 'META-INF/xposed/scope.list',
                       'android.intent.action.PACKAGE_REMOVED', 'android.intent.action.PACKAGE_ADDED',
                       'de.robv.android.xposed.category.MODULE_SETTINGS', 'org.lsposed.manager'):
            self.assertIn(symbol, dex.strings)
        for symbol in ('com.chaosz.lockpanel', 'lockpanel.json', 'lockpanel.apk'):
            self.assertNotIn(symbol, dex.strings)
