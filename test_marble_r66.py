"""Offline r66 verification: generic 3rd-party Xposed loader, power double-click wallet shortcut, 120/90Hz SurfaceFlinger 1035 sync, and release readback."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from build_marble_glass import digest
from inspect_marble_version import identify
from marble_image import Image
import marble_about_r65 as about65
import marble_about_r66 as about
import marble_r65 as r65
import marble_r66 as r
from marble_data276 import RC, SCRIPT
from test_marble_r63_hook import _Dex, _dex_from_apk
from test_marble_sync import STUBS
from test_marble_refresh_verify import STUB, SETTINGS
from test_marble_charge_reply import BROADCAST

SDK = '/mnt/d/dev_tools/android-sdk/platforms/android-35/android.jar'
XPOSED_API = '/mnt/d/system/MiCardCompatFresh/hook/tsm-shared-uid-compat/app/libs/xposed-api-82.jar'


class NativeUserScopesTests(unittest.TestCase):
    def test_cpp_parser_matcher_and_lsposed_gate(self):
        text = (r.ASSETS / 'native/marblehook.cpp').read_text()
        parser_src = text[
            text.index('struct UserModuleEntry {'):
            text.index('std::string match_user_modules_for_process(')
        ]
        gate_src = text[
            text.index('    // Only yield to an enabled framework'):
            text.index('    read_system_scopes();')
        ]
        with TemporaryDirectory() as tmp:
            cpp = Path(tmp) / 'test_native.cpp'
            cpp.write_text('''#include <cassert>
#include <iostream>
#include <mutex>
#include <set>
#include <string>
#include <string_view>
#include <vector>
#include <sys/stat.h>

#define LOGI(...) ((void)0)
#define F_OK 0
std::set<std::string> g_files;
int access(const char* p, int) { return g_files.count(p) ? 0 : -1; }
''' + parser_src + '''
bool gate_active;
void run_gate() {
    gate_active = false;
''' + gate_src + '''
    gate_active = true;
}

int main() {
    // 1. Valid multi-module JSON with escaped quotes and sub-process matching
    std::string doc = R"JSON({
      "modules": [
        {"id":"com.mod.one","apk":"/data/app/one/base.apk","splits":[],"entries":["com.mod.One"],"scopes":["com.target.app","android"]},
        {"id":"com.mod.two","apk":"/data/app/two/base.apk","splits":["/data/app/two/split.apk"],"entries":["com.mod.Two"],"scopes":["com.target.app","*","com.other.app"]}
      ]
    })JSON";
    auto entries = parse_user_scopes_json(doc);
    assert(entries.size() == 2);
    // Wildcard "*" must be stripped
    assert(match_user_modules_from_entries(entries, "com.unrelated.app").empty());
    // Both match com.target.app and its subprocess com.target.app:push
    auto m1 = match_user_modules_from_entries(entries, "com.target.app");
    assert(m1.find("com.mod.one") != std::string::npos && m1.find("com.mod.two") != std::string::npos);
    assert(m1.front() == '[' && m1.back() == ']');
    auto msub = match_user_modules_from_entries(entries, "com.target.app:push");
    assert(msub == m1);
    // Only mod.one matches android
    auto mand = match_user_modules_from_entries(entries, "android");
    assert(mand.find("com.mod.one") != std::string::npos && mand.find("com.mod.two") == std::string::npos);
    // Malformed & empty inputs never crash and return empty
    assert(parse_user_scopes_json("").empty());
    assert(parse_user_scopes_json("{").empty());
    assert(parse_user_scopes_json(R"({"modules":[]})").empty());
    assert(parse_user_scopes_json(R"({"modules":[{"id":"x","scopes":["*"]}]})").empty());

    // 2. LSPosed framework yield gate still active
    g_files = {"org.lsposed.manager"}; run_gate(); assert(gate_active);
    for (auto id : {"zygisk_lsposed", "riru_lsposed", "zygisk_lsposed_mod"}) {
        std::string p = std::string("/data/adb/modules/") + id + "/";
        g_files = {p + "module.prop"}; run_gate(); assert(!gate_active);
        g_files.insert(p + "disable"); run_gate(); assert(gate_active);
        g_files = {p + "module.prop", p + "remove"}; run_gate(); assert(gate_active);
    }
    return 0;
}
''')
            binary = Path(tmp) / 'test_native'
            subprocess.run(['g++', '-std=c++20', str(cpp), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


class GenericXposedRuntimeTests(unittest.TestCase):
    def test_scope_codec_runtime_dispatch_and_xposed_api(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Minimal stubs for host JVM verification
            stubs = {
                'android/content/Context': '''public class Context {
                    public final android.content.pm.PackageManager pm = new android.content.pm.PackageManager();
                    public android.content.pm.PackageManager getPackageManager() { return pm; }
                    public ContentResolver getContentResolver() { return null; }
                    public String getPackageName() { return "com.target.app"; }
                    public android.content.pm.ApplicationInfo getApplicationInfo() { return null; }
                }''',
                'android/content/pm/ApplicationInfo': '''public class ApplicationInfo {
                    public boolean enabled; public String publicSourceDir; public String[] splitPublicSourceDirs;
                    public String nativeLibraryDir;
                }''',
                'android/content/pm/PackageManager': '''public class PackageManager {
                    public static class NameNotFoundException extends Exception {}
                    public ApplicationInfo getApplicationInfo(String id, int flags) throws NameNotFoundException {
                        throw new NameNotFoundException();
                    }
                }''',
                'android/provider/Settings': '''public class Settings {
                    public static class Global {
                        public static final java.util.Map<String,Integer> data = new java.util.HashMap<>();
                        public static int getInt(android.content.ContentResolver r, String k, int fb) {
                            return data.getOrDefault(k, fb);
                        }
                    }
                }''',
                'android/util/Log': '''public class Log {
                    public static int i(String t, String m) { return 0; }
                    public static int w(String t, String m) { return 0; }
                    public static int e(String t, String m) { return 0; }
                    public static int e(String t, String m, Throwable e) { return 0; }
                }''',
                'dalvik/system/PathClassLoader': '''public class PathClassLoader extends ClassLoader {
                    public final String dexPath;
                    public final String libDir;
                    public PathClassLoader(String path, ClassLoader parent) {
                        super(parent); this.dexPath = path; this.libDir = null;
                    }
                    public PathClassLoader(String path, String lib, ClassLoader parent) {
                        super(parent); this.dexPath = path; this.libDir = lib;
                    }
                }''',
                'org/json/JSONException': '''public class JSONException extends Exception {
                    public JSONException(String m) { super(m); }
                }''',
                'org/json/JSONArray': '''public class JSONArray {
                    final java.util.List<Object> list = new java.util.ArrayList<>();
                    public JSONArray() {}
                    public JSONArray(String raw) throws JSONException {
                        int[] pos = new int[] { 0 };
                        Object parsed = JSONObject.parseValue(raw.trim(), pos);
                        if (!(parsed instanceof JSONArray)) throw new JSONException("not arr");
                        list.addAll(((JSONArray) parsed).list);
                    }
                    public JSONArray put(Object v) { list.add(v); return this; }
                    public int length() { return list.size(); }
                    public String optString(int i, String fb) {
                        Object v = (i >= 0 && i < list.size()) ? list.get(i) : null;
                        return v == null ? fb : String.valueOf(v);
                    }
                    public JSONObject optJSONObject(int i) {
                        Object v = (i >= 0 && i < list.size()) ? list.get(i) : null;
                        return v instanceof JSONObject ? (JSONObject) v : null;
                    }
                    public String toString() {
                        StringBuilder sb = new StringBuilder("[");
                        for (int i = 0; i < list.size(); i++) {
                            if (i > 0) sb.append(',');
                            Object v = list.get(i);
                            if (v instanceof String) sb.append('"').append(v).append('"');
                            else sb.append(v);
                        }
                        return sb.append(']').toString();
                    }
                }''',
                'org/json/JSONObject': '''public class JSONObject {
                    final java.util.Map<String, Object> map = new java.util.LinkedHashMap<>();
                    public JSONObject() {}
                    public JSONObject(String raw) throws JSONException {
                        int[] pos = new int[] { 0 };
                        Object parsed = parseValue(raw.trim(), pos);
                        if (!(parsed instanceof JSONObject)) throw new JSONException("not obj");
                        map.putAll(((JSONObject) parsed).map);
                    }
                    static void ws(String s, int[] p) { while (p[0] < s.length() && Character.isWhitespace(s.charAt(p[0]))) p[0]++; }
                    static String parseStr(String s, int[] p) throws JSONException {
                        ws(s, p);
                        if (p[0] >= s.length() || s.charAt(p[0]) != '"') throw new JSONException("str");
                        p[0]++;
                        StringBuilder sb = new StringBuilder();
                        while (p[0] < s.length() && s.charAt(p[0]) != '"') sb.append(s.charAt(p[0]++));
                        if (p[0] >= s.length()) throw new JSONException("eof");
                        p[0]++;
                        return sb.toString();
                    }
                    static Object parseValue(String s, int[] p) throws JSONException {
                        ws(s, p);
                        char c = s.charAt(p[0]);
                        if (c == '"') return parseStr(s, p);
                        if (c == '{') {
                            p[0]++; JSONObject o = new JSONObject(); ws(s, p);
                            if (p[0] < s.length() && s.charAt(p[0]) == '}') { p[0]++; return o; }
                            while (p[0] < s.length()) {
                                String k = parseStr(s, p); ws(s, p); p[0]++;
                                o.put(k, parseValue(s, p)); ws(s, p);
                                if (s.charAt(p[0]) == ',') { p[0]++; continue; }
                                if (s.charAt(p[0]) == '}') { p[0]++; return o; }
                                throw new JSONException("obj");
                            }
                        }
                        if (c == '[') {
                            p[0]++; JSONArray a = new JSONArray(); ws(s, p);
                            if (p[0] < s.length() && s.charAt(p[0]) == ']') { p[0]++; return a; }
                            while (p[0] < s.length()) {
                                a.put(parseValue(s, p)); ws(s, p);
                                if (s.charAt(p[0]) == ',') { p[0]++; continue; }
                                if (s.charAt(p[0]) == ']') { p[0]++; return a; }
                                throw new JSONException("arr");
                            }
                        }
                        if (s.startsWith("true", p[0])) { p[0] += 4; return Boolean.TRUE; }
                        if (s.startsWith("false", p[0])) { p[0] += 5; return Boolean.FALSE; }
                        throw new JSONException("val");
                    }
                    public JSONObject put(String k, Object v) throws JSONException { map.put(k, v); return this; }
                    public java.util.Iterator<String> keys() { return map.keySet().iterator(); }
                    public boolean optBoolean(String k, boolean fb) {
                        Object v = map.get(k); return v instanceof Boolean ? (Boolean) v : fb;
                    }
                    public String optString(String k, String fb) {
                        Object v = map.get(k); return v == null ? fb : String.valueOf(v);
                    }
                    public JSONObject optJSONObject(String k) {
                        Object v = map.get(k); return v instanceof JSONObject ? (JSONObject) v : null;
                    }
                    public JSONArray optJSONArray(String k) {
                        Object v = map.get(k); return v instanceof JSONArray ? (JSONArray) v : null;
                    }
                    public String toString() {
                        StringBuilder sb = new StringBuilder("{");
                        boolean first = true;
                        for (java.util.Map.Entry<String, Object> e : map.entrySet()) {
                            if (!first) sb.append(',');
                            first = false;
                            sb.append('"').append(e.getKey()).append("\\":");
                            Object v = e.getValue();
                            if (v instanceof String) sb.append('"').append(v).append('"');
                            else sb.append(v);
                        }
                        return sb.append('}').toString();
                    }
                }''',
            }
            for name, src in stubs.items():
                p = root / (name + '.java')
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('package ' + name.rsplit('/', 1)[0].replace('/', '.') + ';\n' + src)

            harness = root / 'test/GenericReplay.java'
            harness.parent.mkdir(parents=True, exist_ok=True)
            harness.write_text(r'''package test;

import cn.syhx.marblehook.Scope;
import cn.syhx.marblehook.core.MarbleHookRuntime;
import cn.syhx.marblehook.core.MarbleHookRuntime.ModuleSpec;
import de.robv.android.xposed.*;
import de.robv.android.xposed.callbacks.XC_LoadPackage;
import android.content.Context;
import android.content.pm.ApplicationInfo;
import java.lang.reflect.Method;
import java.util.*;

public class GenericReplay {
    public static int zygoteCalls;
    public static int loadCalls;
    public static String lastPkg;
    public static String lastModPath;

    public static class GoodMod implements IXposedHookZygoteInit, IXposedHookLoadPackage {
        public void initZygote(StartupParam sp) {
            zygoteCalls++;
            lastModPath = sp.modulePath;
        }
        public void handleLoadPackage(XC_LoadPackage.LoadPackageParam lpp) {
            loadCalls++;
            lastPkg = lpp.packageName;
        }
    }

    public static class CrashingMod implements IXposedHookLoadPackage {
        public void handleLoadPackage(XC_LoadPackage.LoadPackageParam lpp) {
            throw new RuntimeException("simulated buggy 3rd-party module");
        }
    }

    public static void main(String[] args) throws Throwable {
        // 1. Scope codec roundtrip & validation
        Map<String, Scope.UserModuleConfig> map = new LinkedHashMap<>();
        map.put("com.mod.good", new Scope.UserModuleConfig(true, List.of("com.target.app", "android", "*", "../evil")));
        map.put("com.mod.off", new Scope.UserModuleConfig(false, List.of("com.target.app")));
        String encoded = Scope.encodeUserConfig(map);
        Map<String, Scope.UserModuleConfig> decoded = Scope.parseUserConfig(encoded);
        assert decoded.size() == 2;
        assert decoded.get("com.mod.good").enabled;
        assert decoded.get("com.mod.good").scopes.equals(Set.of("com.target.app", "android"));
        assert !decoded.get("com.mod.off").enabled;
        assert Scope.isAllowedModulePath("/data/app/~~abc/com.mod.good/base.apk");
        assert !Scope.isAllowedModulePath("/data/app/~~abc/../evil.apk");
        assert !Scope.isAllowedModulePath("/sdcard/Download/evil.apk");

        // 2. Xposed API 82/93 additions
        assert XposedBridge.getXposedVersion() == 93;
        XC_MethodHook.MethodHookParam param = new XC_MethodHook.MethodHookParam();
        param.setObjectExtra("k", "v");
        assert "v".equals(param.getObjectExtra("k"));
        Object holder = new Object();
        XposedHelpers.setAdditionalInstanceField(holder, "tag", 42);
        assert Integer.valueOf(42).equals(XposedHelpers.getAdditionalInstanceField(holder, "tag"));
        assert Integer.valueOf(42).equals(XposedHelpers.removeAdditionalInstanceField(holder, "tag"));
        assert XposedHelpers.getAdditionalInstanceField(holder, "tag") == null;

        // 3. Generic 3rd-party module dispatch + crash isolation
        Method dispatch = MarbleHookRuntime.class.getDeclaredMethod("dispatchModules", List.class, String.class,
                String.class, ClassLoader.class, ApplicationInfo.class, Context.class);
        dispatch.setAccessible(true);
        Context ctx = new Context();
        ModuleSpec crashMod = new ModuleSpec("com.mod.crash", "/data/app/crash/base.apk", "/data/app/crash/base.apk",
                null, List.of(CrashingMod.class.getName()), Set.of("com.target.app"), false, true);
        ModuleSpec goodMod = new ModuleSpec("com.mod.good", "/data/app/good/base.apk:/data/app/good/split.apk",
                "/data/app/good/base.apk", "/data/app/good/lib/arm64",
                List.of(GoodMod.class.getName()), Set.of("com.target.app"), false, true);
        // Wildcard on user module must never match
        ModuleSpec wildMod = new ModuleSpec("com.mod.wild", "/data/app/w/base.apk", "/data/app/w/base.apk",
                null, List.of(GoodMod.class.getName()), Set.of("*"), false, true);
        assert !wildMod.matches("com.target.app", "com.target.app");
        assert goodMod.matches("com.target.app", "com.target.app:remote");

        // Dispatch crashing module + good module together; good module MUST still execute cleanly!
        dispatch.invoke(null, List.of(crashMod, goodMod, wildMod), "com.target.app", "com.target.app:remote",
                GenericReplay.class.getClassLoader(), null, ctx);
        assert zygoteCalls == 1 : "zygoteCalls=" + zygoteCalls;
        assert loadCalls == 1 : "loadCalls=" + loadCalls;
        assert "com.target.app".equals(lastPkg);
        assert "/data/app/good/base.apk".equals(lastModPath);

        // Idempotent re-dispatch does not double-load
        dispatch.invoke(null, List.of(goodMod), "com.target.app", "com.target.app",
                GenericReplay.class.getClassLoader(), null, ctx);
        assert loadCalls == 1;
        System.out.println("Generic Xposed runtime replay passed");
    }
}
''')
            core_src = r.ROOT / 'marble-hook-r63/core/src'
            sources = [
                *root.rglob('*.java'),
                r.ASSETS / 'Scope.java',
                r.ASSETS / 'core/MarbleHookRuntime.java',
                r.ASSETS / 'core/xposed/XposedBridge.java',
                r.ASSETS / 'core/xposed/XC_MethodHook.java',
                r.ASSETS / 'core/xposed/XposedHelpers.java',
                r.ASSETS / 'core/xposed/IXposedHookInitPackageResources.java',
                r.ASSETS / 'core/xposed/XC_InitPackageResources.java',
                core_src / 'de/robv/android/xposed/IXposedHookLoadPackage.java',
                core_src / 'de/robv/android/xposed/IXposedHookZygoteInit.java',
                core_src / 'de/robv/android/xposed/XC_MethodReplacement.java',
                core_src / 'de/robv/android/xposed/callbacks/XC_LoadPackage.java',
            ]
            subprocess.run(['javac', '--release', '11', '-cp', SDK, '-d', tmp, *map(str, sources)], check=True)
            subprocess.run(['java', '-ea', '-cp', tmp + ':' + SDK, 'test.GenericReplay'], check=True)

    def test_module_archive_scans_legacy_and_modern_entries(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            apk = root / 'modern.apk'
            with ZipFile(apk, 'w') as zf:
                zf.writestr('META-INF/xposed/java_init.list', '# modern entry\ncom.example.ModEntry\n')
                zf.writestr('META-INF/xposed/scope.list', 'system_framework\ncom.example.target\n*\n')
            probe = root / 'Probe.java'
            probe.write_text('''package cn.syhx.marblehook.settings;
            import java.util.*;
            public class Probe {
                public static void main(String[] args) throws Throwable {
                    ModuleArchive m = new ModuleArchive();
                    m.read(args[0]);
                    assert m.modern && !m.legacy;
                    assert m.entries.equals(Set.of("com.example.ModEntry"));
                    assert m.scopes.equals(Set.of("android", "com.example.target"));
                }
            }''')
            subprocess.run(['javac', '--release', '11', '-d', tmp, str(probe),
                            str(r.ASSETS / 'settings-app/src/cn/syhx/marblehook/settings/ModuleArchive.java')], check=True)
            subprocess.run(['java', '-ea', '-cp', tmp, 'cn.syhx.marblehook.settings.Probe', str(apk)], check=True)

    def test_r66_compiled_artifacts_integrity(self):
        core = _Dex((r.ASSETS / 'out/marblehook-core.dex').read_bytes())
        self.assertIn('parseUserModules', core.strings)
        self.assertIn('Lde/robv/android/xposed/XSharedPreferences;', core.strings)
        self.assertIn('getXposedVersion', core.strings)
        self.assertIn('/data/app/', core.strings)

        so_bytes = (r.ASSETS / 'out/libmarblehook.so').read_bytes()
        self.assertIn(b'/data/system/marblehook/scopes.json', so_bytes)
        self.assertIn(b'(Ljava/lang/String;ZLjava/lang/String;)V', so_bytes)

        wallet_dex, = _dex_from_apk(r.ASSETS / 'out/wallet-compat.apk')[:1]
        self.assertIn('getMaxMultiPressPowerCount', wallet_dex.strings)
        self.assertIn('explicitlyEnabledAndPinned', wallet_dex.strings)
        self.assertIn('com.android.se', wallet_dex.strings)
        self.assertIn('sendStateChangedBroadcast', wallet_dex.strings)

        for name in ('MarbleHookSettings.apk', 'marblehook-builtin.apk'):
            badging = subprocess.check_output(['aapt2', 'dump', 'badging', str(r.ASSETS / 'out' / name)], text=True)
            self.assertIn("versionCode='66' versionName='r66'", badging)


class PowerShortcutReplayTests(unittest.TestCase):
    def test_power_double_click_overrides_flashlight_and_disabled(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_tsm = root / 'MITSMClient.apk'
            fake_tsm.write_bytes(b'pinned-tsm-apk')
            tsm_sha = sha256(fake_tsm.read_bytes()).hexdigest()

            pinned = root / 'cn/syhx/tsmcompat/PinnedApk.java'
            pinned.parent.mkdir(parents=True, exist_ok=True)
            pinned.write_text(f'''package cn.syhx.tsmcompat;
            import java.io.File;
            final class PinnedApk {{
                static boolean matches(File f) {{ return f.getPath().equals("{fake_tsm}") && f.length() == {fake_tsm.stat().st_size}; }}
            }}''')

            harness = root / 'cn/syhx/tsmcompat/ShortcutReplay.java'
            harness.write_text(r'''package cn.syhx.tsmcompat;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.provider.Settings;
import java.lang.reflect.Method;
import java.util.*;
import de.robv.android.xposed.XC_MethodHook;

public class ShortcutReplay {
    public static class FakeDisplayPolicy {
        public boolean awake = true;
        public boolean isAwake() { return awake; }
    }
    public static class FakePwmEx {
        public boolean underwater = false;
        public boolean isUnderwaterCameraMode() { return underwater; }
    }
    public static class FakePwm {
        public Context mContext;
        public FakeDisplayPolicy mDefaultDisplayPolicy = new FakeDisplayPolicy();
        public FakePwmEx mHwPWMEx = new FakePwmEx();
        public boolean policyBlocked = false;
        public int wakeCount = 0;
        public boolean hasPowerKeyPolicy(int flag) { return policyBlocked; }
        public void wakeUpFromWakeKey(int d, long t, int k, boolean down, int dev) { wakeCount++; }
    }

    public static void main(String[] args) throws Throwable {
        // Register hooks via stubbed XposedHelpers in test classpath
        PowerShortcutCompat.install(ShortcutReplay.class.getClassLoader());
        Context ctx = new Context(args[0]);
        FakePwm pwm = new FakePwm();
        pwm.mContext = ctx;

        XC_MethodHook maxHook = StubXposed.hooks.get("getMaxMultiPressPowerCount");
        XC_MethodHook pressHook = StubXposed.hooks.get("powerPress");
        assert maxHook != null && pressHook != null;

        // 1. Disabled (syhx_tsm_power_shortcut=0): never intercepts, flashlight stays untouched
        Settings.Global.values.put("syhx_tsm_power_shortcut", 0);
        XC_MethodHook.MethodHookParam mp = new XC_MethodHook.MethodHookParam();
        mp.thisObject = pwm;
        mp.setResult(1);
        maxHook.dispatchAfter(mp);
        assert Integer.valueOf(1).equals(mp.getResult());

        XC_MethodHook.MethodHookParam pp = new XC_MethodHook.MethodHookParam();
        pp.thisObject = pwm;
        pp.args = new Object[] { 5000L, 2, 0, false };
        pressHook.dispatchBefore(pp);
        pressHook.dispatchAfter(pp);
        assert !pp.returnEarly && ctx.launched.isEmpty();

        // 2. Enabled (syhx_tsm_power_shortcut=1): promotes maxMultiPress 1 -> 2 and intercepts double-press
        Settings.Global.values.put("syhx_tsm_power_shortcut", 1);
        mp = new XC_MethodHook.MethodHookParam();
        mp.thisObject = pwm;
        mp.setResult(1);
        maxHook.dispatchAfter(mp);
        assert Integer.valueOf(2).equals(mp.getResult());

        // Single press (count=1) and triple press (count=3) are NEVER intercepted
        for (int cnt : new int[] {1, 3}) {
            pp = new XC_MethodHook.MethodHookParam();
            pp.thisObject = pwm;
            pp.args = new Object[] { 6000L, cnt, 0, false };
            pressHook.dispatchBefore(pp);
            pressHook.dispatchAfter(pp);
            assert !pp.returnEarly && ctx.launched.isEmpty();
        }

        // Double press while screen is OFF: wakes screen & launches DoubleClickActivity, suppresses flashlight
        pwm.mDefaultDisplayPolicy.awake = false;
        pp = new XC_MethodHook.MethodHookParam();
        pp.thisObject = pwm;
        pp.args = new Object[] { 10_000L, 2, 0, true };
        pressHook.dispatchBefore(pp);
        pressHook.dispatchAfter(pp);
        assert pp.returnEarly && pwm.wakeCount == 1 && ctx.launched.size() == 1;
        assert "com.miui.tsmclient/.ui.quick.DoubleClickActivity".equals(ctx.launched.get(0));

        // Debounce within 1000ms: suppresses flashlight AND avoids duplicate launch
        pp = new XC_MethodHook.MethodHookParam();
        pp.thisObject = pwm;
        pp.args = new Object[] { 10_500L, 2, 0, false };
        pressHook.dispatchBefore(pp);
        pressHook.dispatchAfter(pp);
        assert pp.returnEarly && ctx.launched.size() == 1;

        // After 1000ms while screen is ON: launches again without extra wake
        pwm.mDefaultDisplayPolicy.awake = true;
        pp = new XC_MethodHook.MethodHookParam();
        pp.thisObject = pwm;
        pp.args = new Object[] { 11_200L, 2, 0, false };
        pressHook.dispatchBefore(pp);
        pressHook.dispatchAfter(pp);
        assert pp.returnEarly && pwm.wakeCount == 1 && ctx.launched.size() == 2;

        // Underwater camera mode or policy block: does not launch
        pwm.mHwPWMEx.underwater = true;
        pp = new XC_MethodHook.MethodHookParam();
        pp.thisObject = pwm;
        pp.args = new Object[] { 13_000L, 2, 0, false };
        pressHook.dispatchBefore(pp);
        pressHook.dispatchAfter(pp);
        assert !pp.returnEarly && ctx.launched.size() == 2;

        System.out.println("PowerShortcutCompat replay passed");
    }
}
''')
            # Minimal host stubs for shortcut replay
            host_stubs = {
                'android/content/ComponentName': '''public class ComponentName {
                    public final String pkg, cls;
                    public ComponentName(String p, String c) { pkg = p; cls = c; }
                    public String flattenToShortString() { return pkg + "/" + cls.replace(pkg, ""); }
                }''',
                'android/content/Intent': '''public class Intent {
                    public static final int FLAG_ACTIVITY_NEW_TASK = 0x10000000;
                    public static final int FLAG_ACTIVITY_CLEAR_TOP = 0x04000000;
                    public ComponentName cmp; public int flags;
                    public Intent setComponent(ComponentName c) { cmp = c; return this; }
                    public Intent addFlags(int f) { flags |= f; return this; }
                }''',
                'android/content/ContentResolver': 'public class ContentResolver {}',
                'android/content/pm/ApplicationInfo': 'public class ApplicationInfo { public String sourceDir; }',
                'android/content/pm/PackageManager': '''public class PackageManager {
                    public final String dir;
                    public PackageManager(String d) { dir = d; }
                    public ApplicationInfo getApplicationInfo(String p, int f) {
                        ApplicationInfo a = new ApplicationInfo(); a.sourceDir = dir; return a;
                    }
                }''',
                'android/content/Context': '''public class Context {
                    public final android.content.pm.PackageManager pm;
                    public final java.util.List<String> launched = new java.util.ArrayList<>();
                    public Context(String dir) { pm = new android.content.pm.PackageManager(dir); }
                    public ContentResolver getContentResolver() { return new ContentResolver(); }
                    public android.content.pm.PackageManager getPackageManager() { return pm; }
                    public void startActivityAsUser(Intent i, android.os.UserHandle u) {
                        launched.add(i.cmp.flattenToShortString());
                    }
                }''',
                'android/os/Handler': 'public class Handler {}',
                'android/os/UserHandle': 'public class UserHandle { public static final UserHandle CURRENT = new UserHandle(); }',
                'android/provider/Settings': '''public class Settings {
                    public static class Global {
                        public static final java.util.Map<String,Integer> values = new java.util.HashMap<>();
                        public static int getInt(android.content.ContentResolver r, String k, int fb) {
                            return values.getOrDefault(k, fb);
                        }
                    }
                }''',
                'android/view/KeyEvent': 'public class KeyEvent { public static final int KEYCODE_POWER = 26; }',
                'cn/syhx/tsmcompat/StubXposed': '''public class StubXposed {
                    public static final java.util.Map<String, de.robv.android.xposed.XC_MethodHook> hooks = new java.util.HashMap<>();
                }''',
                'de/robv/android/xposed/XposedBridge': '''public class XposedBridge {
                    public static void log(String s) {}
                    public static void unhookMethod(java.lang.reflect.Member m, XC_MethodHook c) {}
                }''',
                'de/robv/android/xposed/XposedHelpers': '''public class XposedHelpers {
                    public static void findAndHookMethod(String cls, ClassLoader cl, String m, Object... args) {
                        cn.syhx.tsmcompat.StubXposed.hooks.put(m, (XC_MethodHook) args[args.length - 1]);
                    }
                    public static Class<?> findClass(String c, ClassLoader cl) { return Object.class; }
                    public static Object getObjectField(Object o, String f) {
                        try { return o.getClass().getField(f).get(o); } catch (Exception e) { throw new RuntimeException(e); }
                    }
                    public static Object getStaticObjectField(Class<?> c, String f) {
                        try { return c.getField(f).get(null); } catch (Exception e) { throw new RuntimeException(e); }
                    }
                    public static Object callStaticMethod(Class<?> c, String m, Object... args) { return null; }
                    public static Object callMethod(Object o, String m, Object... args) {
                        try {
                            for (java.lang.reflect.Method mt : o.getClass().getMethods()) {
                                if (mt.getName().equals(m) && mt.getParameterCount() == args.length) return mt.invoke(o, args);
                            }
                            throw new NoSuchMethodException(m);
                        } catch (Exception e) { throw new RuntimeException(e); }
                    }
                }''',
            }
            for name, src in host_stubs.items():
                p = root / (name + '.java')
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('package ' + name.rsplit('/', 1)[0].replace('/', '.') + ';\n' + src)

            sources = [
                *root.rglob('*.java'),
                r.ASSETS / 'core/xposed/XC_MethodHook.java',
                r.ASSETS / 'wallet/PowerShortcutCompat.java',
            ]
            subprocess.run(['javac', '--release', '11', '-d', tmp, *map(str, sources)], check=True)
            subprocess.run(['java', '-ea', '-cp', tmp, 'cn.syhx.tsmcompat.ShortcutReplay', str(fake_tsm)], check=True)


class RefreshAndPowerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = Image(r.BASE)
        cls.worker = r.workers(r.SCRIPT, base.dump(r.SCRIPT)).decode()
        cls.init = r.workers(r.RC, base.dump(r.RC)).decode()

    def run_worker(self, extra='', mode='', seconds=20):
        stub = STUBS + STUB + SETTINGS + BROADCAST + '''
set -- ''' + mode + '''
getprop() {
    case $1 in
        debug.tracing.screen_state) log screen; screen ;;
        debug.tracing.plug_type) log plug; plug ;;
        persist.sys.hn_screen_freq) echo 2 ;;
        persist.sys.marble.r45_defaults_seeded|sys.boot_completed) echo 1 ;;
        msc.agp.screen_default_freq) echo 2 ;;
        *) exit 92 ;;
    esac
}
sleep() {
    clock=$((clock+$1))
    if [ "$clock" -ge ''' + str(seconds) + ''' ]; then echo timer >&3; exit 0; fi
}
''' + extra + '\n'
        result = subprocess.run(['bash'], input=stub + self.worker, text=True, capture_output=True,
                                check=True, timeout=5)
        return result.stderr.splitlines()

    def test_all_four_modes_apply_1035_and_settings(self):
        subprocess.run(['sh', '-n'], input=self.worker, text=True, check=True)
        for cur_freq, sf_mode, low, high in ((0, 0, 60, 60), (3, 2, 90, 90), (1, 1, 120, 120), (2, 1, 60, 120)):
            with self.subTest(cur_freq=cur_freq):
                log = self.run_worker(f'freq() {{ echo {cur_freq}; }}\nscreen() {{ echo 1; }}')
                self.assertIn(f'0 call SurfaceFlinger 1035 i32 {sf_mode}', log)
                self.assertIn(f'0 0 put system min_refresh_rate {low}.0', log)
                self.assertIn(f'0 0 put system peak_refresh_rate {high}.0', log)
                self.assertNotIn('timer', log)

    def test_1035_failure_retries_on_wake_and_exits_on_screen_off(self):
        # Screen off + 1035 failure => exits immediately without writing settings or looping
        asleep = self.run_worker('service() { echo "Result: Parcel(error)"; }\nscreen() { echo 1; }', seconds=300)
        self.assertNotIn('timer', asleep)
        self.assertEqual(asleep.count('0 screen'), 1)
        self.assertFalse(any('put system min_refresh_rate' in line for line in asleep))

        # Screen on + transient 1035 failure => retries at t=2 and succeeds
        wake = self.run_worker('''
service() {
    log "$@"
    if [ "$1" = check ]; then
        echo "Service $2: found"
        return 0
    fi
    [ "${clock:-0}" -ge 2 ] && echo "Result: Parcel(NULL)" || echo "Result: Parcel(ERR)"
}
freq() { echo 1; }
screen() { echo 2; }
''', seconds=10)
        self.assertEqual(wake.count('0 call SurfaceFlinger 1035 i32 1'), 2)
        self.assertIn('0 0 put system peak_refresh_rate 120.0', wake)

    def test_charge_polling_and_screen_off_exit_preserved(self):
        unplugged = self.run_worker('plug() { echo 0; }', 'charge', 300)
        self.assertNotIn('timer', unplugged)
        self.assertEqual([line.split()[-1] for line in unplugged if 'broadcast ' in line], ['0'])
        for state in (1, 3, 4):
            asleep = self.run_worker(f'screen() {{ echo {state}; }}', seconds=300)
            self.assertNotIn('timer', asleep)
            self.assertEqual(asleep.count('0 screen'), 1)


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        archive = r.OUT / r.NAME
        if not archive.exists():
            self.skipTest('r66 archive not built yet')
        self.archive = archive

    def test_release_identity_mixed_rejection_and_verify(self):
        from build_marble_r66 import preflight, verify_image
        self.assertEqual(identify(self.archive), r.RELEASE)
        self.assertEqual(identify(r.BASE), 'r63-marble-data276')
        report = json.loads(self.archive.with_suffix('.verification.json').read_text())
        self.assertEqual(report['sha256'], digest(self.archive))
        self.assertEqual(report['archive_bytes'], self.archive.stat().st_size)
        base = json.loads(r.BASE_RECORD.read_text())
        changed = {name for name, row in report['entries'].items()
                   if row['sha256'] != base[name.removesuffix('.img') + '_a']['sha256']}
        self.assertEqual(changed, {'system.img', 'product.img', 'vendor.img'})

        released = Image(self.archive)
        baseline = Image(r.BASE)
        original_dump = Image.dump
        for path, pin in r.PINS.items():
            self.assertEqual(sha256(released.dump(path)).hexdigest(), pin, path)
            old_payload = r65.system_payload(path, original_dump(baseline, path)) if path in r65.PINS else original_dump(baseline, path)
            if sha256(old_payload).hexdigest() == pin:
                continue
            def mixed(image, requested, option='--cat', *, path=path, old_payload=old_payload):
                if image.path == self.archive and requested == path:
                    return old_payload
                return original_dump(image, requested, option)
            with self.subTest(path=path), patch.object(Image, 'dump', mixed):
                with self.assertRaises(ValueError):
                    identify(self.archive)

        preflight()
        verify_image(self.archive)


if __name__ == '__main__':
    unittest.main()
