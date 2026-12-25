"""检查成品中四条改动和 r58 的边界。"""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

import build_r59 as build
from stage_r50_system import read

SYSTEM = build.OUT / 'system.img'
VENDOR = build.OUT / 'vendor.img'


class GestureNodeTests(TestCase):
    def test_direct_goodix_and_fallback(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            node = root / 'enabled'
            source = (build.wake.HERE / 'MarbleTouch.java').read_text()
            source = source.replace('/sys/class/touch/touch_dev/gesture_double_tap_enabled', str(node))
            (root / 'MarbleTouch.java').write_text(source)
            (root / 'NodeTest.java').write_text("""
package com.android.server.policy;
import android.os.HwBinder;
import android.provider.Settings.Secure;
import java.nio.file.*;
import java.util.concurrent.ScheduledThreadPoolExecutor;

class NodeTest {
    public static void main(String[] args) throws Exception {
        var field = MarbleTouch.class.getDeclaredField("worker");
        field.setAccessible(true);
        var worker = (ScheduledThreadPoolExecutor) field.get(null);
        var context = new android.content.Context();
        var sent = new java.util.ArrayList<Integer>();
        var path = Path.of(args[0]);
        try {
            Files.writeString(path, "0");
            Secure.setting = 1;
            MarbleTouch.restore(context);
            worker.submit(() -> {}).get();
            assert Files.readString(path).equals("1");
            MarbleTouch.manual(context, 0);
            worker.submit(() -> {}).get();
            assert Files.readString(path).equals("0") && HwBinder.calls == 0;
            Files.delete(path);
            Files.createDirectory(path);
            HwBinder.service = (code, request, reply, flags) -> sent.add(request.values.get(2));
            MarbleTouch.apply(context, null, 1);
            worker.submit(() -> {}).get();
            assert sent.equals(java.util.List.of(1));
            Files.delete(path);
            MarbleTouch.apply(context, null, 0);
            worker.submit(() -> {}).get();
            assert sent.equals(java.util.List.of(1, 0));
        } finally { worker.shutdownNow(); }
    }
}
""")
            subprocess.run(['javac', '--release', '11', '-d', root, *root.glob('*.java'),
                            *build.wake.STUBS], check=True)
            subprocess.run(['java', '-ea', '-cp', root, 'com.android.server.policy.NodeTest', node],
                           check=True, timeout=15)


class ImageTests(TestCase):
    def test_system_services(self):
        jar = read(SYSTEM, build.SERVICES)
        self.assertEqual(build.metadata(jar), read(SYSTEM, build.SERVICES + '.fsv_meta'))
        with ZipFile(BytesIO(read(build.wake.IMAGE, build.SERVICES))) as old, ZipFile(BytesIO(jar)) as new:
            self.assertEqual(old.namelist(), new.namelist())
            spans = {'classes.dex': (0x6357de, 0x6357ee), 'classes4.dex': (0x1634b0, 0x1634bc)}
            for name in old.namelist():
                before, after = old.read(name), new.read(name)
                if name not in spans:
                    self.assertEqual(before, after)
                    continue
                start, end = spans[name]
                self.assertEqual(before[32:start], after[32:start])
                self.assertEqual(before[end:], after[end:])
                self.assertEqual(after, build.patch_services(before, name))
                with TemporaryDirectory() as tmp:
                    dex = Path(tmp) / name
                    dex.write_bytes(after)
                    subprocess.run(['dexdump', '-c', dex], check=True, capture_output=True)

    def test_face(self):
        nodes = build.erofs.inventory(VENDOR)
        self.assertEqual(nodes[build.FACE][0].attrs['security.selinux'], b'u:object_r:hal_face_default_exec:s0')
        for lib in ('libjni_stfaceunlock_api', 'libfacehal_jni', 'libtensorflowlite', 'libtensorflowlite_gpu_delegate'):
            self.assertIn(f'lib64/{lib}.so', nodes)
        manifest = read(VENDOR, 'etc/vintf/manifest/android.hardware.biometrics.face-service.facehal.xml')
        self.assertIn(b'IFace/default', manifest)
        prop = read(SYSTEM, build.PROP)
        self.assertIn(b'ro.config.support_face_mode=1\n', prop)
        self.assertIn(b'ro.config.support_facepay_mode=0\n', prop)

    def test_touch(self):
        magic = read(SYSTEM, build.wake.PATH)
        self.assertEqual(sha256(magic).hexdigest(), build.wake.TARGET)
        with ZipFile(BytesIO(magic)) as jar:
            self.assertIn(b'/sys/class/touch/touch_dev/gesture_double_tap_enabled', jar.read('classes.dex'))
        rc = read(VENDOR, 'etc/init/vendor.xiaomi.hw.touchfeature@1.0-service.rc')
        self.assertIn(b'chmod 0660 /sys' + build.GESTURE.encode(), rc)
        self.assertIn(b'genfscon sysfs ' + build.GESTURE.encode(), read(VENDOR, 'etc/selinux/vendor_sepolicy.cil'))

    def test_share_and_original_packages(self):
        self.assertEqual(read(SYSTEM, build.PROP), read(build.wake.IMAGE, build.PROP).replace(
            b'msc.wifi.multip2p_capability=2', b'msc.wifi.multip2p_capability=1'))
        for path in ('system/app/HonorShare/HonorShare.apk', 'system/app/HnNearby/HnNearby.apk',
                     'system/priv-app/MicrosoftYourPhoneCompanion/MicrosoftYourPhoneCompanion.apk',
                     'system/priv-app/DeviceIntegrationService/DeviceIntegrationService.apk',
                     'system/app/CrossDeviceServiceBroker/CrossDeviceServiceBroker.apk',
                     'system/framework/telephony-common.jar', 'system/framework/hnTelephony-common.jar',
                     'system/priv-app/SystemUI/SystemUI.apk'):
            self.assertEqual(sha256(read(SYSTEM, path)).digest(), sha256(read(build.wake.IMAGE, path)).digest())
