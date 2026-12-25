from hashlib import sha256
import json
from unittest import TestCase
from zipfile import ZipFile

from build_marble_r63_panel import SRC, PINS
from test_marble_r63_hook import _Dex, _dex_from_apk, _resolve, XPOSED


class Panel(TestCase):
    def test_scope_and_entry(self):
        config = json.loads((SRC / 'lockpanel.json').read_text())
        self.assertEqual(config['scopes'], ['com.android.systemui'])
        self.assertIs(config['defaultScope'], False)
        self.assertEqual(config['id'], 'com.chaosz.lockpanel')
        self.assertEqual(config['dex'], '/system/framework/marblehook/lockpanel.apk')
        with ZipFile(SRC / 'lockpanel.apk') as apk:
            self.assertEqual(config['entries'], apk.read('assets/xposed_init').decode().splitlines())
        for path, digest in PINS.items():
            self.assertEqual(sha256((SRC / path.split('/')[-1]).read_bytes()).hexdigest(), digest)

    def test_bridge(self):
        core = _Dex((SRC / 'marblehook-core.dex').read_bytes())
        classes = core.classes()
        panel, = _dex_from_apk(SRC / 'lockpanel.apk')
        for kind, symbols in [('fields', panel.fields), ('methods', panel.methods)]:
            for owner, name, signature in symbols:
                if owner.startswith(XPOSED):
                    self.assertTrue(_resolve(classes, owner, (name, signature), kind), (owner, name, signature))

    def test_settings_and_runtime(self):
        settings, = _dex_from_apk(SRC / 'MarbleHookSettings.apk')
        core = _Dex((SRC / 'marblehook-core.dex').read_bytes())
        for dex in [settings, core]:
            for key in ['com.chaosz.lockpanel', 'defaultScope', 'marble_scope_',
                        PINS['system/framework/marblehook/lockpanel.apk']]:
                self.assertIn(key.encode(), dex.data)
        for key in ['assets/xposed_init', 'META-INF/xposed/java_init.list', 'getInstalledApplications']:
            self.assertIn(key.encode(), settings.data)
