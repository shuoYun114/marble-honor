from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from hashlib import sha256
from zipfile import ZipFile
from io import BytesIO
import marble_r65 as r
import marble_r64 as source
import marble_se276 as se
from marble_image import Image
from build_marble_r63_gallery import PINS as PHOTOS

SDK = '/mnt/d/dev_tools/android-sdk/platforms/android-35/android.jar'
UI = source.ASSETS / 'settings-app/src/cn/syhx'
CORE = r.ROOT / 'marble-hook-r63/core/src'


class AppChecks(unittest.TestCase):
    def test_share_entry_and_features(self):
        system = Image(r.OUT / r.NAME)
        with TemporaryDirectory() as tmp:
            apk = Path(tmp) / 'HnNearby.apk'
            apk.write_bytes(system.dump('system/app/HnNearby/HnNearby.apk'))
            manifest = subprocess.check_output(['aapt2', 'dump', 'xmltree', apk,
                                                '--file', 'AndroidManifest.xml'], text=True)
        self.assertIn('package="com.hihonor.nearby"', manifest)
        for name in ('BLUETOOTH_CONNECT', 'BLUETOOTH_SCAN', 'BLUETOOTH_ADVERTISE', 'NEARBY_WIFI_DEVICES'):
            self.assertRegex(manifest, r'E: uses-permission .*\n\s+A: .*="android\.permission\.' + name + '"')
        request, = [block for block in manifest.split('E: activity ')
                    if '="com.hihonor.nearby.action.PemRequestAction"' in block]
        self.assertIn('="com.hihonor.hwddmp.permission.PermissionRequestActivity"', request)
        self.assertIn('exported(0x01010010)=true', request)
        self.assertNotIn(':permission(', request.split('E: intent-filter')[0])
        self.assertIn('="android.intent.category.DEFAULT"', request)
        vendor = Image(r.OUT / r.NAME, 'vendor')
        self.assertIn(b'name="android.hardware.wifi.direct"', vendor.dump('etc/permissions/android.hardware.wifi.direct.xml'))

    def test_java(self):
        with TemporaryDirectory() as tmp:
            helper = Path(tmp)/'XposedHelpers.java'
            helper.write_text('''package de.robv.android.xposed;
public class XposedHelpers {
    public static XC_MethodHook callback;
    public static void findAndHookMethod(String name, ClassLoader loader, String method, Object... args) {
        assert (name.equals("cd.f") && method.equals("d") && args[2].equals("cd.b")) ||
            (name.equals("miuix.reflect.ReflectionHelper") && method.equals("setFieldValue"));
        callback = (XC_MethodHook)args[args.length-1];
    }
}''')
            bridge = Path(tmp)/'XposedBridge.java'
            bridge.write_text('''package de.robv.android.xposed;
class XposedBridge { static void unhookMethod(java.lang.reflect.Member m, XC_MethodHook h) {} }''')
            xposed = CORE/'de/robv/android/xposed'
            subprocess.run(['javac','--release','11','-classpath',SDK,'-d',tmp,helper,bridge,
                xposed/'XC_MethodHook.java',xposed/'IXposedHookLoadPackage.java', xposed/'callbacks/XC_LoadPackage.java',
                source.ASSETS/'GalleryCompat.java',UI/'marblecheck/Report.java',UI/'marblehook/Scope.java',
                source.ASSETS/'Replay.java'],check=True)
            subprocess.run(['java','-ea','-cp',tmp+':'+SDK,'cn.syhx.marblecheck.Replay'],check=True)

    def test_editor_from_image(self):
        app = Image(r.OUT / r.NAME, 'system_ext')
        for path, digest in PHOTOS.items():
            payload = app.dump(path)
            self.assertEqual(sha256(payload).hexdigest(),digest)
            if path == 'app/MiMediaEditor/MiMediaEditor.apk':
                editor_apk = payload
        with TemporaryDirectory() as tmp:
            apk = Path(tmp)/'editor.apk'
            apk.write_bytes(editor_apk)
            xml = subprocess.check_output(['aapt2','dump','xmltree',apk,'--file','AndroidManifest.xml'],text=True)
            external = xml.split('="com.miui.gallery.editor.photo.app.ExternalPhotoEditor"',1)[1].split('E: activity ',1)[0]
            for key in ('=":photo_editor"','="android.intent.action.EDIT"','="image/*"','="android.intent.category.DEFAULT"'):
                self.assertIn(key,external)
        from test_marble_r63_hook import _Dex
        with ZipFile(BytesIO(editor_apk)) as archive:
            dex = _Dex(archive.read('classes.dex'))
        for text in ('Lcd/f;', 'Lcd/b;', 'Landroid/os/IBinder;', 'getOrCreateActivityResourcesStructLocked',
                     'photo_edit_exported_width', 'photo_edit_exported_height', 'onExport', 'setResult'):
            self.assertIn(text, dex.strings, text)
        self.assertIn(('Lcd/f;', 'd', '(Landroid/os/IBinder;Landroid/content/res/Resources;Lcd/b;)V'),dex.methods)
        classes = dex.classes()
        editor = 'Lcom/miui/gallery/editor/photo/app/PhotoEditor;'
        self.assertEqual(classes[editor.replace('/PhotoEditor;', '/ExternalPhotoEditor;')]['super'], editor)
        for method in [('t0', '(Landroid/content/Intent;)V'), ('w0', '(ILandroid/content/Intent;)V'),
                       ('u0', '(Lb30/j;Landroid/content/Intent;)V')]:
            self.assertIn(method, classes[editor]['methods'])

    def test_factory_wallet(self):
        se.check_host(r.OUT / r.NAME)
        system = Image(r.OUT / r.NAME)
        self.assertEqual(se.identify(system), 'r63-marble-mi-se276')
        for path, entry in [(se.TSM,'com.miui.tsmclient.action.ENTER_TSMCLIENT'),
                ('system/app/MIUIXiaomiAccount/MIUIXiaomiAccount.apk','android.settings.XIAOMI_ACCOUNT_SYNC_SETTINGS')]:
            with TemporaryDirectory() as tmp:
                apk = Path(tmp)/'app.apk'
                apk.write_bytes(system.dump(path))
                cert = subprocess.check_output(['apksigner','verify','--print-certs',apk],text=True)
                self.assertIn('certificate SHA-256 digest: ' + se.XIAOMI,cert)
                xml = subprocess.check_output(['aapt2','dump','xmltree',apk,'--file','AndroidManifest.xml'],text=True)
                activity = next(text for text in xml.split('E: activity ') if '="'+entry+'"' in text)
                self.assertIn('exported(0x01010010)=true',activity)
                self.assertIn('="android.intent.category.DEFAULT"',activity)
                self.assertNotIn(':permission(',activity.split('E: intent-filter')[0])
