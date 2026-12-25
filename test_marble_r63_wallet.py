"""Offline checks against unmodified EROFS images and pinned source APKs."""
import json
import re
import subprocess
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import marble_wallet_r63 as w
import test_marble_r61_vendor as cil
from r46_erofs import inventory
from stage_r50_system import read


def output(*args):
    return subprocess.check_output(args, stderr=subprocess.PIPE, text=True)


def methods(path, owners):
    # Keep declared methods only. References in the DEX method table are insufficient.
    program = r"""
    /Class descriptor/ { owner = substr($4, 2, length($4)-2); keep = index(names, " " owner " ") }
    keep && $1=="name" { method=$3 }
    keep && $1=="type" && substr($3,2,1)=="(" { print owner, method, $3 }
    """
    with subprocess.Popen(['dexdump', path], stdout=subprocess.PIPE) as dex:
        result = subprocess.check_output(['awk', '-v', 'names= ' + ' '.join(owners) + ' ', program],
                                         stdin=dex.stdout, text=True)
        if dex.wait():
            raise ValueError(path)
    return {tuple(line.replace("'", '').split()) for line in result.splitlines()}


class Wallet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(dir=w.ROOT)
        cls.addClassCleanup(temp.cleanup)
        cls.tmp = Path(temp.name)
        cls.images = {part: cil.BASE / (part + '.img') for part in ('system', 'system_ext', 'vendor', 'odm')}
        cls.nodes = {part: inventory(image) for part, image in cls.images.items()}
        cls.plan = w.plan()
        cls.config = json.loads((w.ROOT / 'wallet-compat.json').read_text())
        cls.tsm = w.FILES['system'][w.TSM][0]

    def test_sources(self):
        packages = {
            'MiPayWallet.apk': 'com.mipay.wallet', 'MIUIXiaomiAccount.apk': 'com.xiaomi.account',
            'MINextpay.apk': 'com.miui.nextpay', 'MITSMClient.apk': 'com.miui.tsmclient',
            'miuisystem.apk': 'com.miui.system', 'RtMiCloudSDK.apk': 'com.xiaomi.micloud.sdk',
        }
        for path, digest in w.BUILD_INPUTS.items():
            self.assertEqual(sha256((w.SOURCE / path).read_bytes()).hexdigest(), digest)
        sums = (w.MODULE / 'SHA256SUMS').read_text().splitlines()
        for files in w.FILES.values():
            for source, expected in files.values():
                if not source.is_relative_to(w.MODULE):
                    continue
                self.assertIn(f'{expected}  {source.relative_to(w.MODULE)}', sums)
                manifest = output('aapt', 'dump', 'xmltree', source, 'AndroidManifest.xml')
                self.assertNotIn('HOST_APDU_SERVICE', manifest)
                self.assertNotIn('android.permission.BIND_NFC_SERVICE', manifest)
                if source != self.tsm:
                    self.assertNotRegex(output('aapt', 'dump', 'xmltree', source, 'AndroidManifest.xml'),
                                        r'sharedUserId.*"android.uid.nfc"')
                self.assertIn(w.XIAOMI, output('apksigner', 'verify', '--print-certs', source))
                self.assertIn("package: name='" + packages.pop(source.name) + "'", output('aapt', 'dump', 'badging', source))
        self.assertFalse(packages)
        manifest = output('aapt', 'dump', 'xmltree', self.tsm, 'AndroidManifest.xml')
        self.assertRegex(manifest, r'sharedUserId.*"android.uid.nfc"')
        self.assertIn('com.miui.tsmclient.ui.quick.DoubleClickActivity', manifest)
        self.assertIn('com.miui.permission.ACCESS_ESE', manifest)
        self.assertNotIn('android.permission.NFC_PREFERRED_PAYMENT_INFO', manifest)

    def test_registration_and_dex(self):
        entries = ['cn.syhx.accountcompat.FrameworkEntry', 'cn.syhx.tsmcompat.IsolationEntry']
        self.assertEqual(self.config, dict(id='wallet-compat', enabled=True,
            dex='/system/framework/marblehook/wallet-compat.apk', entries=entries,
            scopes=['android', 'com.xiaomi.account', 'com.miui.tsmclient', 'com.android.se']))
        self.assertIs(self.config['enabled'], True)
        files = self.plan['system']['files']
        self.assertIn('system/etc/marblehook/modules.d/wallet-compat.json', files)
        self.assertEqual(files[self.config['dex'][1:]], files['system/app/WalletCompat/WalletCompat.apk'])
        apk = w.ROOT / 'wallet-compat.apk'
        self.assertIn('99d1f12f77824d5abafcd140405571075a232940aa2feefbeae326236dc05327',
                      output('apksigner', 'verify', '--print-certs', apk))
        output('zipalign', '-c', '4', apk)
        primary = self.tmp / 'classes.dex'
        with ZipFile(apk) as z:
            self.assertEqual(z.read('assets/xposed_init').decode().splitlines(), entries)
            for dex, digest in w.DEX.items():
                self.assertEqual(sha256(z.read(dex)).hexdigest(), digest)
            data = z.read('classes.dex')
            primary.write_bytes(data)
            for token in (b'SYHX-SE', b'AccountVisibilityCompat', b'SystemPropertyCompat',
                          b'eSE route resolved=', b'getRouteDestinationForPreferredPaymentService'):
                self.assertIn(token, data)
            self.assertNotIn(b'AccessControlEnforcer', data)
            for token in (b'oplus', b'BootstrapState', b'nfc_multise_active'):
                self.assertNotIn(token, data.lower() if token == b'oplus' else data)
        owners = ['L' + entry.replace('.', '/') + ';' for entry in entries]
        actual = methods(primary, owners + ['Lcn/syhx/tsmcompat/PinnedApk;', 'Lde/robv/android/xposed/XposedHelpers;'])
        for owner in owners:
            self.assertIn((owner, 'handleLoadPackage', '(Lde/robv/android/xposed/callbacks/XC_LoadPackage$LoadPackageParam;)V'), actual)
            self.assertIn((owner, 'initZygote', '(Lde/robv/android/xposed/IXposedHookZygoteInit$StartupParam;)V'), actual)
        self.assertFalse(any('XposedHelpers' in row[0] for row in actual))
        self.assertIn(('Lcn/syhx/tsmcompat/PinnedApk;', 'isolate', '(Ljava/lang/String;Ljava/lang/Object;Ljava/io/File;)Z'), actual)

    def test_nfc_route_requires_explicit_preferred_se(self):
        source = (w.ROOT / 'src/cn/syhx/tsmcompat/NfcRouteCompat.java').read_text()
        self.assertIn('if (explicitPreferred || fallback) {', source)
        self.assertIn('boolean explicitPreferred = "eSE".equals(preferred) || "eSE1".equals(preferred);', source)
        self.assertIn('boolean fallback = ese && (omapi || service);', source)

    def test_nfc_route_fallback_functional(self):
        root = self.tmp / 'nfc_route_fallback'
        src = root / 'src'
        out = root / 'classes'
        out.mkdir(parents=True, exist_ok=True)
        stubs = {
            'android/content/Context.java': r"""
package android.content;
import android.content.pm.PackageManager;
public class Context {
    public static PackageManager packageManager;
    public PackageManager getPackageManager() { return packageManager; }
}
""",
            'android/content/Intent.java': r"""
package android.content;
public class Intent {
    public String action;
    public String packageName;
    public Intent(String action) { this.action = action; }
    public Intent setPackage(String packageName) { this.packageName = packageName; return this; }
}
""",
            'android/content/pm/ResolveInfo.java': r"""
package android.content.pm;
public class ResolveInfo {}
""",
            'android/content/pm/PackageManager.java': r"""
package android.content.pm;
import android.content.Intent;
public class PackageManager {
    public boolean nfcEse;
    public boolean omapiEse;
    public boolean seService;
    public boolean throwOnResolve;
    public String lastAction;
    public String lastPackage;
    public boolean hasSystemFeature(String name) {
        if ("android.hardware.nfc.ese".equals(name)) return nfcEse;
        if ("android.hardware.se.omapi.ese".equals(name)) return omapiEse;
        return false;
    }
    public ResolveInfo resolveService(Intent intent, int flags) {
        lastAction = intent.action;
        lastPackage = intent.packageName;
        if (throwOnResolve) throw new IllegalStateException("SE service unavailable");
        return seService ? new ResolveInfo() : null;
    }
}
""",
            'android/app/Application.java': r"""
package android.app;
public class Application extends android.content.Context {}
""",
            'android/app/AndroidAppHelper.java': r"""
package android.app;
public final class AndroidAppHelper {
    public static Application current;
    public static Application currentApplication() { return current; }
}
""",
            'android/nfc/NfcAdapter.java': r"""
package android.nfc;
import android.content.Context;
public class NfcAdapter {
    public static NfcAdapter instance;
    public static boolean throwOnGet;
    public static int calls;
    public static NfcAdapter getDefaultAdapter(Context context) {
        calls++;
        if (throwOnGet) throw new IllegalStateException("NFC service unavailable");
        return instance;
    }
}
""",
            'android/nfc/cardemulation/CardEmulation.java': r"""
package android.nfc.cardemulation;
import android.nfc.NfcAdapter;
public class CardEmulation {
    public static CardEmulation instance = new CardEmulation();
    public static boolean throwOnInstance;
    public static RuntimeException instanceFailure;
    public static boolean throwOnRoute;
    public static RuntimeException routeFailure;
    public static String preferred;
    public static CardEmulation getInstance(NfcAdapter adapter) {
        if (throwOnInstance) throw instanceFailure != null ? instanceFailure
                : new UnsupportedOperationException("card emulation unavailable");
        return instance;
    }
    public String getRouteDestinationForPreferredPaymentService() {
        if (throwOnRoute) throw routeFailure != null ? routeFailure
                : new SecurityException("preferred route hidden");
        return preferred;
    }
}
""",
            'android/util/Log.java': r"""
package android.util;
public final class Log {
    public static String lastTag;
    public static String lastMessage;
    public static int calls;
    public static int i(String tag, String message) {
        lastTag = tag;
        lastMessage = message;
        calls++;
        return 0;
    }
}
""",
            'de/robv/android/xposed/XC_MethodHook.java': r"""
package de.robv.android.xposed;
public class XC_MethodHook {
    protected void afterHookedMethod(MethodHookParam param) {}
    public void invokeAfterHookedMethod(MethodHookParam param) { afterHookedMethod(param); }
    public static class MethodHookParam {
        private Object result;
        private boolean throwable;
        public MethodHookParam(Object result) { this.result = result; }
        public boolean hasThrowable() { return throwable; }
        public Object getResult() { return result; }
        public void setResult(Object result) { this.result = result; }
        public void setThrowable(boolean value) { throwable = value; }
    }
    public static class Unhook {}
}
""",
            'de/robv/android/xposed/XposedHelpers.java': r"""
package de.robv.android.xposed;
public final class XposedHelpers {
    public static String className;
    public static ClassLoader classLoader;
    public static String methodName;
    public static XC_MethodHook callback;
    public static XC_MethodHook.Unhook findAndHookMethod(String className, ClassLoader classLoader,
            String methodName, Object... parameterTypesAndCallback) {
        XposedHelpers.className = className;
        XposedHelpers.classLoader = classLoader;
        XposedHelpers.methodName = methodName;
        for (Object value : parameterTypesAndCallback) {
            if (value instanceof XC_MethodHook) callback = (XC_MethodHook) value;
        }
        return new XC_MethodHook.Unhook();
    }
}
""",
            'cn/syhx/tsmcompat/NfcRouteHarness.java': r"""
package cn.syhx.tsmcompat;

import android.app.AndroidAppHelper;
import android.app.Application;
import android.content.Context;
import android.content.pm.PackageManager;
import android.nfc.NfcAdapter;
import android.nfc.cardemulation.CardEmulation;
import android.util.Log;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedHelpers;

public final class NfcRouteHarness {
    private static XC_MethodHook hook;
    private static PackageManager pm;

    private static void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    private static Object call(Object result) {
        XC_MethodHook.MethodHookParam param = new XC_MethodHook.MethodHookParam(result);
        hook.invokeAfterHookedMethod(param);
        return param.getResult();
    }

    private static void reset() {
        AndroidAppHelper.current = new Application();
        Context.packageManager = pm = new PackageManager();
        NfcAdapter.instance = new NfcAdapter();
        NfcAdapter.throwOnGet = false;
        CardEmulation.instance = new CardEmulation();
        CardEmulation.throwOnInstance = false;
        CardEmulation.instanceFailure = null;
        CardEmulation.throwOnRoute = false;
        CardEmulation.routeFailure = null;
        CardEmulation.preferred = null;
        Log.lastTag = null;
        Log.lastMessage = null;
        Log.calls = 0;
    }

    public static void main(String[] args) {
        NfcRouteCompat.install(NfcRouteHarness.class.getClassLoader());
        require("i7.d".equals(XposedHelpers.className), "hook class: " + XposedHelpers.className);
        require("l".equals(XposedHelpers.methodName), "hook method: " + XposedHelpers.methodName);
        require(XposedHelpers.callback != null, "missing hook callback");
        hook = XposedHelpers.callback;

        reset();
        pm.nfcEse = true;
        pm.omapiEse = true;
        require(Integer.valueOf(7).equals(call(7)), "non -1 result changed");
        Object sentinel = new Object();
        require(sentinel == call(sentinel), "object result changed");

        reset();
        pm.nfcEse = true;
        pm.omapiEse = true;
        XC_MethodHook.MethodHookParam thrown = new XC_MethodHook.MethodHookParam(-1);
        thrown.setThrowable(true);
        hook.invokeAfterHookedMethod(thrown);
        require(Integer.valueOf(-1).equals(thrown.getResult()), "throwable result changed");

        reset();
        pm.nfcEse = true;
        pm.omapiEse = true;
        AndroidAppHelper.current = null;
        require(Integer.valueOf(-1).equals(call(-1)), "null app changed");

        reset();
        pm.nfcEse = true;
        pm.omapiEse = true;
        NfcAdapter.instance = null;
        require(Integer.valueOf(-1).equals(call(-1)), "null adapter changed");

        reset();
        pm.nfcEse = true;
        pm.omapiEse = true;
        NfcAdapter.throwOnGet = true;
        require(Integer.valueOf(-1).equals(call(-1)), "adapter failure changed");

        reset();
        CardEmulation.preferred = "eSE";
        require(Integer.valueOf(1).equals(call(-1)), "preferred eSE route");
        reset();
        CardEmulation.preferred = "eSE1";
        require(Integer.valueOf(1).equals(call(-1)), "preferred eSE1 route");
        reset();
        CardEmulation.preferred = "Host";
        require(Integer.valueOf(-1).equals(call(-1)), "Host must not fabricate eSE");
        reset();
        CardEmulation.preferred = "SIM";
        require(Integer.valueOf(-1).equals(call(-1)), "SIM must not fabricate eSE");

        reset();
        pm.nfcEse = false;
        pm.omapiEse = true;
        pm.seService = true;
        require(Integer.valueOf(-1).equals(call(-1)), "missing nfc eSE feature must stay -1");

        reset();
        pm.nfcEse = true;
        pm.omapiEse = false;
        pm.seService = false;
        require(Integer.valueOf(-1).equals(call(-1)), "missing omapi and SE service must stay -1");

        reset();
        pm.nfcEse = true;
        pm.omapiEse = false;
        pm.seService = true;
        require(Integer.valueOf(1).equals(call(-1)), "SE service fallback");
        require("android.se.omapi.ISecureElementService".equals(pm.lastAction), pm.lastAction);
        require("com.android.se".equals(pm.lastPackage), pm.lastPackage);

        reset();
        pm.nfcEse = true;
        pm.omapiEse = true;
        require(Integer.valueOf(1).equals(call(-1)), "ese + omapi fallback");
        require("SYHX-NfcRoute".equals(Log.lastTag), "log tag: " + Log.lastTag);
        require(Log.lastMessage != null && Log.lastMessage.startsWith(
                "[SYHX-NfcRoute] eSE route resolved=1"), "log message: " + Log.lastMessage);
        require(Log.lastMessage.contains("preferred=null"), Log.lastMessage);
        require(Log.lastMessage.contains("ese=true"), Log.lastMessage);
        require(Log.lastMessage.contains("omapi=true"), Log.lastMessage);
        require(Log.lastMessage.contains("service=false"), Log.lastMessage);

        reset();
        pm.nfcEse = true;
        pm.omapiEse = true;
        CardEmulation.throwOnInstance = true;
        CardEmulation.instanceFailure = new SecurityException("hidden");
        require(Integer.valueOf(1).equals(call(-1)), "SecurityException should fall back");

        reset();
        pm.nfcEse = true;
        pm.omapiEse = false;
        pm.seService = false;
        CardEmulation.throwOnInstance = true;
        CardEmulation.instanceFailure = new UnsupportedOperationException("no hce");
        require(Integer.valueOf(-1).equals(call(-1)), "UnsupportedOperationException should stay -1");

        reset();
        pm.nfcEse = true;
        pm.omapiEse = false;
        pm.seService = true;
        CardEmulation.throwOnRoute = true;
        CardEmulation.routeFailure = new RuntimeException("binder");
        require(Integer.valueOf(1).equals(call(-1)), "RuntimeException should fall back");

        reset();
        pm.nfcEse = true;
        pm.omapiEse = false;
        pm.seService = false;
        pm.throwOnResolve = true;
        require(Integer.valueOf(-1).equals(call(-1)), "resolveService failure should stay -1");

        reset();
        pm.nfcEse = true;
        pm.omapiEse = true;
        pm.throwOnResolve = true;
        require(Integer.valueOf(1).equals(call(-1)), "omapi fallback despite resolve failure");

        System.out.println("NFC route fallback checks passed");
    }
}
""",
        }
        for relative, content in stubs.items():
            path = src / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        output('javac', '--release', '8', '-encoding', 'UTF-8', '-d', out,
               *sorted(str(p) for p in src.rglob('*.java')),
               str(w.ROOT / 'src/cn/syhx/tsmcompat/NfcRouteCompat.java'))
        result = subprocess.run(['java', '-ea', '-cp', out, 'cn.syhx.tsmcompat.NfcRouteHarness'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_pinned_tsm_nfc_route_contract(self):
        wanted = {'Li7/d;', 'Li7/e;'}
        captured = {}
        with subprocess.Popen(['dexdump', '-d', str(self.tsm)], stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as proc:
            current = None
            lines = []
            for raw in proc.stdout:
                line = raw.decode('utf-8', 'replace')
                if line.startswith('Class #'):
                    if current is not None:
                        captured[current] = ''.join(lines)
                        lines = []
                        current = None
                        if wanted <= set(captured):
                            break
                    continue
                if current is None:
                    match = re.search(r"Class descriptor  : '(.*)'", line)
                    if match and match.group(1) in wanted:
                        current = match.group(1)
                        lines = [line]
                else:
                    lines.append(line)
            if current is not None:
                captured[current] = ''.join(lines)
            if proc.poll() is None:
                proc.terminate()
                proc.wait()
        d = captured.get('Li7/d;', '')
        e = captured.get('Li7/e;', '')

        def block(text, name):
            marker = "      name          : '" + name + "'"
            start = text.index(marker)
            end = text.find('\n    #', start + len(marker))
            return text[start:end if end >= 0 else len(text)]

        l_block = block(d, 'l')
        self.assertIn("type          : '()I'", l_block)
        self.assertIn('access        : 0x0001 (PUBLIC)', l_block)
        self.assertIn('[4867b8] i7.d.l:()I', l_block)
        self.assertIn('const-string v0, "getSeRouting"', l_block)
        self.assertIn('Lcom/miui/tsmclient/util/d3;.a:(Ljava/lang/Object;Ljava/lang/String;[Ljava/lang/Class;[Ljava/lang/Object;)Ljava/lang/Object;', l_block)
        self.assertIn('Ljava/lang/Exception; -> 0x0015', l_block)
        self.assertIn('const/4 v3, #int -1', l_block)
        self.assertIn('return v3', l_block)

        a_block = block(d, 'a')
        self.assertIn("type          : '()Z'", a_block)
        self.assertIn('[486428] i7.d.a:()Z', a_block)
        self.assertIn('invoke-virtual {v1}, Li7/d;.l:()I', a_block)
        self.assertIn('const/4 v0, #int 1', a_block)
        self.assertIn('if-ne v1, v0, 0008', a_block)

        init = block(e, '<init>')
        self.assertIn('Landroid/os/Build$VERSION;.SDK_INT:I', init)
        self.assertIn('const/16 v1, #int 30', init)
        self.assertIn('if-le v0, v1, 0014', init)
        self.assertIn('new-instance v0, Li7/d;', init)

    def test_omapi_reader_alias(self):
        owner = 'Lcom/tsmclient/smartcard/terminal/SPISmartMxTerminal;'
        self.assertIn((owner, 'internalConnect', '()V'), methods(self.tsm, [owner]))
        with ZipFile(w.ROOT / 'wallet-compat.apk') as apk:
            primary = apk.read('classes.dex')
        for value in (b'internalConnect', b'mSEService', b'mReader', b'mTerminalName', b'getReaders'):
            self.assertIn(value, primary)
        source = (w.ROOT / 'src/cn/syhx/tsmcompat/IsolationEntry.java').read_text()
        start = source.index('if (call.hasThrowable()', source.index('"internalConnect"'))
        end = source.index('                        });', start)
        body = source[start:end].rsplit('}', 1)[0].replace('android.se.omapi.', '')
        code = self.tmp / 'ReaderAlias.java'
        code.write_text("""
public class ReaderAlias {
    record Reader(String getName) {}
    record SEService(Reader[] getReaders) {}
    static class Call {
        Object thisObject = this;
        boolean failed;
        String name = "eSE1";
        SEService service;
        Reader selected;
        boolean hasThrowable() { return failed; }
    }
    static class XposedBridge { static void log(String msg) {} }
    static class XposedHelpers {
        static Object getObjectField(Object obj, String key) {
            return key.equals("mTerminalName") ? ((Call)obj).name : ((Call)obj).service;
        }
        static void setObjectField(Object obj, String key, Object value) {
            if (!key.equals("mReader")) throw new AssertionError();
            ((Call)obj).selected = (Reader)value;
        }
    }
    static void connect(Call call) {
""" + body + """
    }
    public static void main(String[] args) {
        Call c = new Call();
        Reader alias = new Reader("eSE"), normal = new Reader("eSE1"), sim = new Reader("SIM1");
        c.service = new SEService(new Reader[]{sim,alias,normal});
        connect(c); assert c.selected == null;
        c.service = new SEService(new Reader[]{sim});
        connect(c); assert c.selected == null;
        c.service = new SEService(new Reader[]{sim,alias});
        c.failed = true; connect(c); assert c.selected == null;
        c.failed = false; c.name = "SIM1"; connect(c); assert c.selected == null;
        c.name = "eSE1"; connect(c); assert c.selected == alias;
    }
}
""")
        subprocess.run(['java', '-ea', code], check=True)

    def test_host_methods(self):
        self.assertIn(b'ro.build.version.sdk=37', read(self.images['system'], 'system/build.prop').splitlines())
        pm = 'Lcom/android/server/pm/InstallPackageHelper;'
        policy = 'Lcom/android/server/policy/PhoneWindowManager;'
        hw = 'Lcom/android/server/policy/HwPhoneWindowManager'
        pkg = 'Lcom/android/internal/pm/parsing/pkg/PackageImpl;'
        targets = {
            'services.jar': [
                (pm, 'prepareInitialScanRequest', '(Lcom/android/internal/pm/parsing/pkg/ParsedPackage;IILandroid/os/UserHandle;Ljava/lang/String;Lcom/android/server/pm/InstallSource;)Lcom/android/server/pm/ScanRequest;'),
                (policy, 'powerPress', '(JIIZ)V'), (policy, 'powerMultiPressAction', '(IJZI)V')],
            'services-magic.jar': [(hw+'Ex;', 'launchWalletSwipe', '(Landroid/os/Handler;J)V'),
                                   (hw+';', 'getDefaultWalletPackage', '(Landroid/content/Context;)Ljava/lang/String;')],
            'framework.jar': [
                (pkg, 'setSharedUserId', '(Ljava/lang/String;)' + pkg),
                (pkg, 'getSharedUserId', '()Ljava/lang/String;'), (pkg, 'getRequestedPermissions', '()Ljava/util/Set;'),
                (pkg, 'addUsesPermission', '(Lcom/android/internal/pm/pkg/component/ParsedUsesPermission;)' + pkg),
                ('Lcom/android/internal/pm/pkg/component/ParsedUsesPermissionImpl;', '<init>', '(Ljava/lang/String;IILjava/util/Set;Ljava/util/Set;)V'),
                ('Landroid/content/Context;', 'startActivityAsUser', '(Landroid/content/Intent;Landroid/os/UserHandle;)V')],
            'framework-nfc.jar': [('Landroid/nfc/cardemulation/CardEmulation;', 'getRouteDestinationForPreferredPaymentService', '()Ljava/lang/String;')],
            'MITSMClient.apk': [('Li7/d;', 'l', '()I'), ('Lcom/miui/tsmclient/util/p3;', 'b', '(Landroid/content/Intent;I)V'),
                ('Lcom/miui/tsmclient/util/w0;', 'y', '()Z'),
                ('Lcom/miui/tsmclient/util/p3;', 'f', '(Landroidx/fragment/app/Fragment;ILcom/miui/tsmclient/util/p3$a;Landroid/os/Bundle;)Lcom/miui/tsmclient/util/p3;'),
                ('Lcom/miui/tsmclient/mitsmsdk/DeviceInfoImpl;', 'getDeviceId', '(Landroid/content/Context;)Ljava/lang/String;')],
        }
        with ZipFile(w.ROOT / 'wallet-compat.apk') as z:
            hook = z.read('classes.dex')
        # Recover the actual varargs sent to findAndHookMethod in the signed primary DEX.
        primary = self.tmp / 'hooks.dex'
        primary.write_bytes(hook)
        registers, bindings = {}, {}
        for line in output('dexdump', '-d', primary).splitlines():
            insn = line.split(': ', 1)[-1].split(' // ')[0]
            match = re.search(r'(const-string|const-class|sget-object) (v\d+), (.*)', insn)
            if match:
                op, reg, value = match.groups()
                if op == 'const-string':
                    registers[reg] = value.strip('"')
                elif op == 'const-class':
                    registers[reg] = value
                elif '.TYPE:' in value:
                    registers[reg] = {'Integer': 'I', 'Long': 'J', 'Boolean': 'Z'}.get(value.split(';')[0].split('/')[-1])
            array = re.search(r'filled-new-array(?:/range)? \{([^}]+)\}', insn)
            if array:
                args = [registers.get(r) for r in array[1].split(', ')[:-1]]
            if 'XposedHelpers;.findAndHookMethod:(Ljava/lang/String;' in insn:
                owner, _, method, _ = re.search(r'\{([^}]+)\}', insn)[1].split(', ')
                if registers[owner].startswith('com.android.server.'):
                    bindings[registers[method]] = (registers[owner], ''.join(
                        'L'+t.replace('.', '/')+';' if '.' in t else t for t in args))
        self.assertEqual(set(bindings), {'powerPress', 'launchWalletSwipe', 'prepareInitialScanRequest'})
        for name, required in targets.items():
            path = self.tsm
            if name.endswith('.jar'):
                path = self.tmp / name
                path.write_bytes(read(self.images['system'], 'system/framework/' + name))
            provider = 'Lcom/android/id/impl/IdProviderImpl;'
            actual = methods(path, [r[0] for r in required] + [provider])
            self.assertFalse(set(required) - actual, name + str(set(required) - actual))
            self.assertFalse(any(row[:2] == (provider, 'getVAID') for row in actual))
            for owner, method, desc in required:
                if method != 'powerMultiPressAction':
                    self.assertIn(method.encode(), hook, method)
                if method in bindings:
                    self.assertEqual(bindings[method], (owner[1:-1].replace('/', '.'), desc[1:desc.index(')')]))

    def test_real_parallel_scan(self):
        from io import BytesIO
        from marble_services_r61 import _enable_double_tap, SERVICES

        with ZipFile(BytesIO(read(self.images['system'], SERVICES))) as jar:
            dex = w.patch_scan(_enable_double_tap(jar.read('classes3.dex')))
        self.assertEqual(sha256(dex).hexdigest(),
                         '49bdf927e6cc25fa9856b0551958ed9cfb3dfc40cba45ad4775e3aae9cfa1cf8')
        path = self.tmp / 'scan.dex'
        path.write_bytes(dex)
        with subprocess.Popen(['dexdump', '-d', path], stdout=subprocess.PIPE) as proc:
            dump = subprocess.check_output(['awk', r"""
                /\|\[[0-9a-f]+\]/ { keep = / com.android.server.pm.InstallPackageHelper\./ }
                keep && /\|/ {print}
            """], stdin=proc.stdout, text=True)
            self.assertEqual(proc.wait(), 0)
        parts = re.split(r'\|\[[0-9a-f]+\] com.android.server.pm.InstallPackageHelper\.(\w+):', dump)
        methods = dict(zip(parts[1::2], parts[2::2]))
        chain = ['parallelInstallPackagesFromDirs', 'processParseResult', 'addForInitLIInner',
                 'scanPackageForInitLI', 'prepareInitialScanRequest']
        for caller, callee in zip(chain, chain[1:]):
            self.assertIn('InstallPackageHelper;.' + callee + ':', methods[caller])
        self.assertIn('|0000: invoke-static/range {v24}, Lcom/android/server/pm/InstallPackageHelper;.'
                      'isolateMarbleTsm:(Lcom/android/internal/pm/parsing/pkg/ParsedPackage;)V',
                      methods['addForInitLIInner'].splitlines()[1])
        body = methods['isolateMarbleTsm']
        checks, setter = body.split(';.setSharedUserId:')
        for item in ('com.miui.tsmclient', 'android.uid.nfc', '/' + w.TSM, w.FILES['system'][w.TSM][1],
                     'computeSha256DigestForLargeFile:'):
            self.assertIn(item, checks)
        self.assertEqual(checks.count('if-eqz'), 4)
        self.assertIn(';.addUsesPermission:', setter)

    def test_isolation(self):
        code = self.tmp / 'Check.java'
        code.write_text("""
package cn.syhx.tsmcompat;
import java.io.File;
class Check {
    public static void main(String[] args) throws Exception {
        File original = new File(args[0]);
        String pkg = "com.miui.tsmclient", uid = "android.uid.nfc";
        assert PinnedApk.isolate(pkg, uid, original);
        assert !PinnedApk.isolate("com.android.nfc", uid, original);
        assert !PinnedApk.isolate(pkg, "android.uid.system", original);
        assert !PinnedApk.isolate(pkg, null, original);
        assert !PinnedApk.isolate(pkg, uid, new File(args[1]));
    }
}
""")
        output('javac', '-d', self.tmp, code, w.ROOT / 'src/cn/syhx/tsmcompat/PinnedApk.java')
        output('java', '-ea', '-cp', self.tmp, 'cn.syhx.tsmcompat.Check', self.tsm, code)

    def test_apply(self):
        self.assertEqual(self.plan, json.loads((w.ROOT / 'manifest.json').read_text()))
        for part, apply in [('system', w.apply_system), ('system_ext', w.apply_system_ext)]:
            nodes = self.nodes[part].copy()
            tree = self.tmp / part
            tree.mkdir()
            expected = self.plan[part]['files']
            for path in expected:
                for parent in Path(path).parents:
                    if str(parent) in nodes:
                        (tree / parent).mkdir(parents=True, exist_ok=True)
            self.assertEqual(apply(tree, nodes), sorted(expected))
            self.assertEqual(sum(f['bytes'] for f in expected.values()), self.plan[part]['bytes'])
            for path in nodes.keys() - self.nodes[part].keys():
                node, length = nodes[path]
                self.assertEqual(node.attrs, {'security.selinux': b'u:object_r:system_file:s0'})
                self.assertEqual((node.uid, node.gid), (0, 0))
                if path in expected:
                    data = (tree / path).read_bytes()
                    self.assertEqual(node.mode, 0o100644)
                    self.assertEqual(length, len(data))
                    self.assertEqual(expected[path], dict(bytes=length, sha256=sha256(data).hexdigest()))
                else:
                    self.assertEqual(node.mode, 0o40755)
            with self.assertRaises(FileExistsError):
                apply(tree, nodes)
        priv = ET.parse(self.tmp / 'system' / w.PRIV).find('privapp-permissions')
        self.assertEqual(priv.get('package'), 'com.miui.tsmclient')
        self.assertEqual({e.get('name') for e in priv.findall('permission')},
                         {'android.permission.'+n for n in ('WRITE_SECURE_SETTINGS', 'READ_PRIVILEGED_PHONE_STATE', 'NFC_TRANSACTION_EVENT')})
        libs = ET.parse(self.tmp / 'system_ext' / w.LIBS).findall('library')
        self.assertEqual({lib.get('name') for lib in libs}, {'micloud-sdk', 'com.miui.system'})
        for lib in libs:
            self.assertTrue((self.tmp / lib.get('file')[1:]).is_file())

    def test_vendor_services(self):
        vendor = self.images['vendor']
        for service, binary, lib in [('mlipay@1.1', 'mlipayd@1.1', 'libmlipay@1.1.so'),
                                     ('mtdservice@1.3', 'mtd@1.3', 'libmt@1.3.so')]:
            rc = read(vendor, f'etc/init/vendor.xiaomi.hardware.{service}-service.rc')
            self.assertIn(('/vendor/bin/' + binary).encode(), rc)
            self.assertIn(f'etc/vintf/manifest/manifest_vendor.xiaomi.hardware.{service.split("@")[0]}.xml', self.nodes['vendor'])
            for path in ('bin/' + binary, 'lib64/' + lib):
                elf = self.tmp / Path(path).name
                elf.write_bytes(read(vendor, path))
                deps = re.findall(r'NEEDED.*?\[(.*?)\]', output('readelf', '-d', elf))
                if path.startswith('bin/'):
                    self.assertIn(lib, deps)
                needed = {line.split()[-1] for line in output('nm', '-D', '-u', elf).splitlines()
                          if '6xiaomi' in line}
                self.assertTrue(needed)
                for dep in deps:
                    if dep.startswith('vendor.xiaomi.') or dep == lib:
                        target = self.tmp / dep
                        target.write_bytes(read(vendor, 'lib64/' + dep))
                        exports = output('nm', '-D', '--defined-only', target)
                        needed.difference_update(line.split()[-1] for line in exports.splitlines())
                self.assertFalse(needed, needed)

    def test_nfc(self):
        for part in ('vendor', 'odm'):
            self.assertEqual(self.plan[part], {'files': {}, 'bytes': 0})
            for path in self.nodes[part]:
                if path.startswith('etc/') and re.search(r'nfc.*\.conf|\.ini$|nfc.*permissions.*xml$', path, re.I):
                    self.assertNotIn(b'ESE_WHITELIST_APP', read(self.images[part], path))
        self.assertIn('etc/permissions/sku_marble/android.hardware.se.omapi.ese.xml', self.nodes['odm'])
        for name in ('SmartcardService', 'NfcNci_45', 'HnPanPayService', 'HnSEService'):
            path, = [p for p in self.nodes['system'] if p.endswith('/'+name+'.apk')]
            apk = self.tmp / (name + '.apk')
            apk.write_bytes(read(self.images['system'], path))
            if name == 'SmartcardService':
                owner = 'Lcom/android/se/SecureElementService;'
                self.assertIn("package: name='com.android.se'", output('aapt', 'dump', 'badging', apk))
                self.assertIn('android.se.omapi.ISecureElementService',
                              output('aapt', 'dump', 'xmltree', apk, 'AndroidManifest.xml'))
                expected = {(owner, 'onCreate', '()V'),
                            ('Lcom/android/se/Terminal;', 'getName', '()Ljava/lang/String;'),
                            ('Lcom/android/se/security/AccessControlEnforcer;', 'dump', '(Ljava/io/PrintWriter;)V'),
                            ('Lcom/android/se/security/ChannelAccess;', 'toString', '()Ljava/lang/String;')}
                self.assertLessEqual(expected, methods(apk, [x[0] for x in expected]))
            if name == 'NfcNci_45':
                manifest = output('aapt', 'dump', 'xmltree', apk, 'AndroidManifest.xml')
                self.assertRegex(manifest, r'sharedUserId.*"android.uid.nfc"')
                self.assertIn('483013ce65e1b0e10ad76a2eb80409a2a2b8b35ebe81a33b1f6edd7facbd64dc',
                              output('apksigner', 'verify', '--print-certs', apk))
            with ZipFile(apk) as z:
                dex = z.read('classes.dex')
                self.assertNotIn(b'ESE_WHITELIST_APP', dex)
                if name == 'SmartcardService':
                    for token in (b'com.hihonor.permission.SE_ACCESS', b'isPrivilageHashPackage',
                                  b'android.permission.SECURE_ELEMENT_PRIVILEGED_OPERATION'):
                        self.assertIn(token, dex)

    def test_zero_conflicts(self):
        self.assertFalse(any('selinux/' in p for part in self.plan.values() for p in part['files']))
        for revised, addition in ((False, ''), (True, cil.vendor.ADDITION)):
            base = cil.check_policy(addition, revised=revised)[0]
            final, counts, _, _ = cil.check_policy(addition + w.CIL, revised=revised)
            self.assertEqual((counts['neverallow'], counts['neverallowx']), (7607, 579))
            self.assertEqual(base, final)
            print(f'r{61 if revised else 59}: {len(base)} existing, 0 new conflicts')
