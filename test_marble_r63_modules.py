import json
from hashlib import sha256
from pathlib import Path
import subprocess
import tempfile
import unittest
from zipfile import ZipFile

from marble_panel_r63 import MODULE_PINS
from test_marble_r63_hook import _Dex, _dex_from_apk, _resolve, XPOSED

ROOT = Path(__file__).resolve().parent
SRC = ROOT / 'marble-modules-r63'
OLD = ROOT / 'marble-panel-r63'


class InstalledModules(unittest.TestCase):
    def test_real_legacy_and_modern_archives(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with ZipFile(base / 'new.apk', 'w') as z:
                z.writestr('META-INF/xposed/java_init.list', 'demo.Entry')
                z.writestr('META-INF/xposed/scope.list', '# comment\ncom.demo.first\r\nandroid\ncom.demo.first\ncom.demo.second # demo')
            with ZipFile(base / 'legacy.apk', 'w') as z:
                z.writestr('assets/xposed_init', '# entry\nsample.Module\n')
            with ZipFile(base / 'ordinary.apk', 'w') as z:
                z.writestr('assets/info', 'demo')
            test = base / 'IndexTest.java'
            test.write_text('''package cn.syhx.marblehook.settings;
import java.io.File;
import java.util.*;
class IndexTest {
    public static void main(String[] paths) throws Exception {
        ModuleArchive installed = new ModuleArchive();
        installed.read(paths[0]);
        assert installed.legacy && !installed.modern;
        installed.addScope("com.android.systemui");
        assert installed.scopes.equals(Set.of("com.android.systemui"));
        ModuleArchive modern = new ModuleArchive();
        modern.read(paths[1]);
        assert modern.modern && !modern.legacy;
        assert modern.scopes.equals(Set.of("android", "com.demo.first", "com.demo.second"));
        ModuleArchive legacy = new ModuleArchive();
        legacy.read(paths[2]);
        assert legacy.legacy && legacy.entries.equals(Set.of("sample.Module"));
        ModuleArchive ordinary = new ModuleArchive();
        ordinary.read(paths[3]);
        assert !ordinary.modern && !ordinary.legacy && ordinary.scopes.isEmpty();
        assert ModuleArchive.sameApk(new File(paths[0]), new File(paths[0]));
        assert !ModuleArchive.sameApk(new File(paths[0]), new File(paths[1]));
    }
}''')
            helper = next((ROOT / 'marble-hook-r63/settings-app/src').rglob('ModuleArchive.java'))
            subprocess.run(['javac', '--release', '11', '-d', tmp, helper, test], check=True)
            subprocess.run(['java', '-ea', '-cp', tmp, 'cn.syhx.marblehook.settings.IndexTest',
                            OLD / 'lockpanel.apk', base / 'new.apk', base / 'legacy.apk', base / 'ordinary.apk'], check=True)
            scope = subprocess.check_output(['aapt2', 'dump', 'resources', OLD / 'lockpanel.apk'], text=True)
            self.assertIn('["com.android.systemui"]', scope)

    def test_no_fixed_module_in_ui_or_core(self):
        settings, = _dex_from_apk(SRC / 'MarbleHookSettings.apk')
        core = _Dex((SRC / 'marblehook-core.dex').read_bytes())
        for dex in (settings, core):
            self.assertNotIn('com.chaosz.lockpanel', dex.strings)
            self.assertNotIn('lockpanel.json', dex.strings)
            self.assertNotIn(MODULE_PINS['system/framework/marblehook/lockpanel.apk'], dex.strings)
        for entry in ['xposedscope', 'getStringArray', 'META-INF/xposed/scope.list',
                      'android.intent.action.PACKAGE_ADDED', 'android.intent.action.PACKAGE_REMOVED',
                      'android.intent.action.PACKAGE_CHANGED', 'getInstalledApplications']:
            self.assertIn(entry, settings.strings)
        self.assertNotIn('系统 Hook 接管 · 全部应用', settings.strings)
        self.assertNotIn('loadExternalModules', core.strings)
        panel, = _dex_from_apk(OLD / 'lockpanel.apk')
        classes = core.classes()
        for kind, symbols in [('fields', panel.fields), ('methods', panel.methods)]:
            for owner, name, signature in symbols:
                if owner.startswith(XPOSED):
                    self.assertTrue(_resolve(classes, owner, (name, signature), kind))

    def test_release(self):
        for path, digest in MODULE_PINS.items():
            name = Path(path).name
            file = (SRC if (SRC / name).exists() else OLD) / name
            self.assertEqual(sha256(file.read_bytes()).hexdigest(), digest)
        self.assertFalse(json.loads((OLD / 'lockpanel.json').read_text())['defaultScope'])

    def test_gallery_compat(self):
        config = json.loads((SRC / 'gallery-compat.json').read_text())
        self.assertEqual(config['scopes'], ['com.miui.gallery'])
        self.assertTrue(config['enabled'])
        self.assertEqual(config['dex'], '/system/framework/marblehook/gallery-compat.apk')
        dex, = _dex_from_apk(SRC / 'gallery-compat.apk')
        self.assertIn('L' + config['entries'][0].replace('.', '/') + ';', dex.classes())
        for symbol in ['miuix.reflect.ReflectionHelper', 'setFieldValue', 'mFactory2',
                       'com.android.internal.policy.PhoneLayoutInflater', 'Landroid/view/LayoutInflater;']:
            self.assertIn(symbol, dex.strings)
        self.assertEqual(len(dex.classes()), 2)
