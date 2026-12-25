package cn.syhx.marblehook.builtin;

import cn.syhx.marblehook.Scope;
import android.app.AndroidAppHelper;
import android.app.Application;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.database.ContentObserver;
import android.os.Handler;
import android.os.Looper;
import android.os.Message;
import android.os.SystemClock;
import android.provider.Settings;
import android.system.Os;
import android.util.Log;

import de.robv.android.xposed.IXposedHookLoadPackage;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedBridge;
import de.robv.android.xposed.XposedHelpers;
import de.robv.android.xposed.callbacks.XC_LoadPackage;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStreamReader;
import java.lang.reflect.Constructor;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashSet;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

public final class BuiltinEntry implements IXposedHookLoadPackage {
    private static final String TAG = "MarbleBuiltin";

    private static final String SETTINGS = "cn.syhx.marblehook.settings";
    private static final Flag REFRESH = new Flag("global_120hz", false);
    private static final Flag DOWNGRADE = new Flag("core_patch_downgrade", true);
    private static final Flag AUTH_CREAK = new Flag("core_patch_authcreak", false);
    private static final Flag DIGEST_CREAK = new Flag("core_patch_digest_creak", false);
    private static final Flag FLAG_SECURE = new Flag("disable_flag_secure", false);
    private static final Flag THERMAL = new Flag("disable_thermal", false);
    private static final Flag LBS = new Flag("honor_lbs", true);

    private static final String PKG_ANDROID = "android";
    private static final String PKG_HONOR_LBS = "com.hihonor.lbs";
    private static final String PKG_HONOR_SYSTEMSERVER = "com.hihonor.systemserver";
    private static final String PKG_HONOR_CHR = "com.hihonor.android.chr";

    private static final long CHR_RETRY_INTERVAL_MS = 60_000L;
    private static final AtomicBoolean FACTORY_HAL_MISSING = new AtomicBoolean(false);
    private static final AtomicBoolean CHR_IMONITOR_MISSING = new AtomicBoolean(false);
    private static final AtomicBoolean USER_SYNC_ATTACHED = new AtomicBoolean(false);
    private static final AtomicLong CHR_LAST_MSG1_MS = new AtomicLong(0L);
    private static final AtomicLong CHR_LAST_MSG2_MS = new AtomicLong(0L);
    private static final ExecutorService SYNC_EXECUTOR = Executors.newSingleThreadExecutor();

    private static final String CLS_DEVICE_INFO_EX =
            "com.hihonor.systemserver.deviceinfo.HwDeviceInfoExServiceEx";
    private static final String CLS_DEVICE_INFO_HANDLER = CLS_DEVICE_INFO_EX + "$1";
    private static final String CLS_MONITOR_LOG_MANAGER =
            "com.hihonor.android.chr.MonitorLogManager";
    private static final String CLS_IMONITOR_EVENT_STREAM =
            "com.hihonor.android.util.IMonitorEx$EventStreamEx";
    private static final String CLS_PROTOCOL_LOG_MANAGER =
            "com.hihonor.android.chr.ProtocolLogManager";

    private static final String CLS_APP_REQUEST_OBSERVER =
            "com.android.server.display.mode.DisplayModeDirector$AppRequestObserver";
    private static final String CLS_PMS_UTILS = "com.android.server.pm.PackageManagerServiceUtils";
    private static final String CLS_AMS = "com.android.server.am.ActivityManagerService";
    private static final String CLS_L5_A = "L5.a";
    private static final String CLS_SYSTEM_PROPERTIES = "android.os.SystemProperties";

    private static final String KEY_MANUFACTURER = "ro.product.manufacturer";
    private static final String VALUE_MANUFACTURER = "HONOR";

    public BuiltinEntry() {
    }

    private static final class Flag {
        final String key;
        final String property;
        final boolean fallback;
        volatile long expires;
        boolean value;

        Flag(String name, boolean fallback) {
            key = "marble_hook_" + name;
            property = "persist.marble.hook." + name;
            this.fallback = fallback;
        }

        boolean enabled() {
            long now = SystemClock.elapsedRealtime();
            if (now < expires) return value;
            String setting = readGlobal(key);
            if ("1".equals(setting) || "0".equals(setting)) {
                value = "1".equals(setting);
            } else {
                value = fallback;
                value = readProperty(property, value);
            }
            expires = now + 1000;
            return value;
        }
    }

    private static String readGlobal(String key) {
        try {
            Application app = AndroidAppHelper.currentApplication();
            if (app != null) {
                return Settings.Global.getString(app.getContentResolver(), key);
            }
        } catch (RuntimeException ignored) {
            // SettingsProvider may still be starting.
        }
        return null;
    }

    private static boolean readProperty(String key, boolean fallback) {
        try {
            Method get = Class.forName(CLS_SYSTEM_PROPERTIES)
                    .getMethod("getBoolean", String.class, boolean.class);
            return (Boolean) get.invoke(null, key, fallback);
        } catch (ReflectiveOperationException | SecurityException ignored) {
            return fallback;
        }
    }

    @Override
    public void handleLoadPackage(XC_LoadPackage.LoadPackageParam lpparam) {
        try {
            if (lpparam == null) {
                return;
            }
            String pkg = lpparam.packageName;
            if (PKG_ANDROID.equals(pkg)) {
                hookGlobalRefreshRate(lpparam);
                hookDowngradeInstall(lpparam);
                hookDisplayThermal(lpparam.classLoader);
                hookUserModuleSync(lpparam.classLoader);
            } else if (SETTINGS.equals(pkg)) {
                String bridge = SETTINGS + ".MarbleHookStatusBridge";
                XposedHelpers.findAndHookMethod(bridge, lpparam.classLoader, "isHookActive",
                        de.robv.android.xposed.XC_MethodReplacement.returnConstant(Boolean.TRUE));
                XposedHelpers.findAndHookMethod(bridge, lpparam.classLoader, "getActiveSummary",
                        new XC_MethodHook() {
                            @Override protected void beforeHookedMethod(MethodHookParam param) {
                                param.setResult(System.getProperty("cn.syhx.marblehook.status", "active"));
                            }
                        });
            } else if (PKG_HONOR_LBS.equals(pkg)) {
                hookHonorLbs(lpparam);
            } else if (PKG_HONOR_SYSTEMSERVER.equals(pkg)) {
                hookHonorDeviceInfo(lpparam);
            } else if (PKG_HONOR_CHR.equals(pkg)) {
                hookHonorChr(lpparam);
            } else if ("com.hihonor.android.launcher".equals(pkg)
                    && pkg.equals(lpparam.processName)) {
                XposedHelpers.findAndHookMethod("com.hihonor.android.launcher.Settings",
                        lpparam.classLoader, "handleLoadPiflows", SharedPreferences.class,
                        new XC_MethodHook() {
                            @Override protected void beforeHookedMethod(MethodHookParam param) {
                                SharedPreferences prefs = (SharedPreferences) param.args[0];
                                if (prefs.getBoolean("marble_r63_piflow_init", false)) return;
                                SharedPreferences.Editor edit = prefs.edit();
                                if (!prefs.getBoolean("CYCLE_SCROLL_ENABLE", false)) {
                                    edit.putBoolean("PIFLOW_NEWS_SWITCH", true);
                                }
                                edit.putBoolean("marble_r63_piflow_init", true).apply();
                            }
                        });
            } else {
                Log.i(TAG, "No builtin hooks for package " + pkg);
            }
        } catch (Throwable t) {
            Log.e(TAG, "handleLoadPackage failed: " + t);
        }
    }

    // ---------------------------------------------------------------------
    // (0) Sync enabled third-party Xposed module configs to /data/system/marblehook/scopes.json
    // ---------------------------------------------------------------------
    private void hookUserModuleSync(ClassLoader loader) {
        try {
            Class<?> amsClass = XposedHelpers.findClass(CLS_AMS, loader);
            XposedHelpers.findAndHookMethod(amsClass, "finishBooting", new XC_MethodHook() {
                @Override
                protected void afterHookedMethod(MethodHookParam param) {
                    if (!USER_SYNC_ATTACHED.compareAndSet(false, true)) return;
                    try {
                        final Context ctx = (Context) XposedHelpers.getObjectField(param.thisObject, "mContext");
                        if (ctx == null) return;
                        attachUserModuleSync(ctx);
                    } catch (Throwable t) {
                        Log.e(TAG, "attachUserModuleSync failed", t);
                    }
                }
            });
            Log.i(TAG, "Hooked " + CLS_AMS + "#finishBooting for user module sync");
        } catch (Throwable t) {
            Log.e(TAG, "Failed to hook AMS#finishBooting", t);
        }
    }

    private static void attachUserModuleSync(final Context ctx) {
        scheduleUserModuleSync(ctx);
        try {
            Handler handler = new Handler(Looper.getMainLooper());
            ctx.getContentResolver().registerContentObserver(
                    Settings.Global.getUriFor(Scope.USER_MODULES_KEY),
                    false,
                    new ContentObserver(handler) {
                        @Override
                        public void onChange(boolean selfChange) {
                            scheduleUserModuleSync(ctx);
                        }
                    });
        } catch (Throwable t) {
            Log.w(TAG, "Failed to register user module settings observer: " + t);
        }
        try {
            IntentFilter filter = new IntentFilter();
            filter.addAction(Intent.ACTION_PACKAGE_ADDED);
            filter.addAction(Intent.ACTION_PACKAGE_REMOVED);
            filter.addAction(Intent.ACTION_PACKAGE_REPLACED);
            filter.addAction(Intent.ACTION_PACKAGE_CHANGED);
            filter.addDataScheme("package");
            ctx.registerReceiver(new BroadcastReceiver() {
                @Override
                public void onReceive(Context context, Intent intent) {
                    scheduleUserModuleSync(ctx);
                }
            }, filter);
        } catch (Throwable t) {
            Log.w(TAG, "Failed to register user module package receiver: " + t);
        }
    }

    private static void scheduleUserModuleSync(final Context ctx) {
        SYNC_EXECUTOR.execute(() -> syncUserModulesNow(ctx));
    }

    static String buildUserScopesPayload(PackageManager pm, String rawConfig) {
        Map<String, Scope.UserModuleConfig> parsed = Scope.parseUserConfig(rawConfig);
        JSONArray modules = new JSONArray();
        for (Map.Entry<String, Scope.UserModuleConfig> entry : parsed.entrySet()) {
            String modPkg = entry.getKey();
            Scope.UserModuleConfig cfg = entry.getValue();
            if (cfg == null || !cfg.enabled || cfg.scopes.isEmpty()) continue;
            try {
                ApplicationInfo app = pm.getApplicationInfo(modPkg, PackageManager.GET_META_DATA);
                if (app == null || !app.enabled || !Scope.isAllowedModulePath(app.publicSourceDir)) {
                    continue;
                }
                Set<String> javaEntries = readModuleEntries(app.publicSourceDir, app.splitPublicSourceDirs);
                if (javaEntries.isEmpty()) continue;

                JSONObject item = new JSONObject();
                item.put("id", modPkg);
                item.put("apk", app.publicSourceDir);

                JSONArray splitsArr = new JSONArray();
                if (app.splitPublicSourceDirs != null) {
                    for (String split : app.splitPublicSourceDirs) {
                        if (Scope.isAllowedModulePath(split)) splitsArr.put(split);
                    }
                }
                item.put("splits", splitsArr);

                if (app.nativeLibraryDir != null && Scope.isAllowedModulePath(app.nativeLibraryDir)
                        && new File(app.nativeLibraryDir).isDirectory()) {
                    item.put("nativeLibDir", app.nativeLibraryDir);
                }

                JSONArray entriesArr = new JSONArray();
                for (String cls : javaEntries) entriesArr.put(cls);
                item.put("entries", entriesArr);

                JSONArray scopesArr = new JSONArray();
                for (String target : cfg.scopes) {
                    if (Scope.isValidPackageName(target)) scopesArr.put(target);
                }
                if (scopesArr.length() == 0) continue;
                item.put("scopes", scopesArr);
                modules.put(item);
            } catch (Throwable ignored) {
                // Skip uninstalled or unreadable module cleanly.
            }
        }
        try {
            JSONObject root = new JSONObject();
            root.put("modules", modules);
            return root.toString();
        } catch (Throwable t) {
            return "{\"modules\":[]}";
        }
    }

    private static Set<String> readModuleEntries(String baseApk, String[] splits) {
        Set<String> entries = new LinkedHashSet<>();
        readEntriesFromApk(baseApk, entries);
        if (splits != null) {
            for (String split : splits) {
                if (Scope.isAllowedModulePath(split)) {
                    readEntriesFromApk(split, entries);
                }
            }
        }
        return entries;
    }

    private static void readEntriesFromApk(String apkPath, Set<String> entries) {
        if (apkPath == null) return;
        try (ZipFile zip = new ZipFile(apkPath)) {
            for (String entryPath : new String[] {"assets/xposed_init", "META-INF/xposed/java_init.list"}) {
                ZipEntry ze = zip.getEntry(entryPath);
                if (ze == null) continue;
                try (BufferedReader reader = new BufferedReader(
                        new InputStreamReader(zip.getInputStream(ze), StandardCharsets.UTF_8))) {
                    String line;
                    while ((line = reader.readLine()) != null) {
                        String cls = line.split("#", 2)[0].trim();
                        if (cls.matches("[a-zA-Z_$][a-zA-Z0-9_$.]*")) {
                            entries.add(cls);
                        }
                    }
                }
            }
        } catch (IOException ignored) {
        }
    }

    private static void syncUserModulesNow(Context ctx) {
        try {
            String raw = Settings.Global.getString(ctx.getContentResolver(), Scope.USER_MODULES_KEY);
            String payload = buildUserScopesPayload(ctx.getPackageManager(), raw);
            File dir = new File(Scope.USER_SCOPES_DIR);
            if (!dir.exists() && !dir.mkdirs()) {
                Log.w(TAG, "Cannot create " + Scope.USER_SCOPES_DIR);
                return;
            }
            try { Os.chmod(dir.getPath(), 0755); } catch (Throwable ignored) {}
            File tmp = new File(Scope.USER_SCOPES_FILE + ".tmp");
            File target = new File(Scope.USER_SCOPES_FILE);
            try (FileOutputStream fos = new FileOutputStream(tmp)) {
                fos.write(payload.getBytes(StandardCharsets.UTF_8));
                fos.getFD().sync();
            }
            try { Os.chmod(tmp.getPath(), 0644); } catch (Throwable ignored) {}
            if (!tmp.renameTo(target)) {
                Log.w(TAG, "Atomic rename failed for " + Scope.USER_SCOPES_FILE);
            } else {
                Log.i(TAG, "Synced user scopes (" + payload.length() + " bytes)");
            }
        } catch (Throwable t) {
            Log.e(TAG, "syncUserModulesNow failed", t);
        }
    }

    private void hookDisplayThermal(ClassLoader loader) throws ReflectiveOperationException {
        Class<?> temperature = XposedHelpers.findClass("android.os.Temperature", loader);
        Method status = temperature.getMethod("getStatus");
        Method value = temperature.getMethod("getValue");
        Method type = temperature.getMethod("getType");
        Method name = temperature.getMethod("getName");
        Constructor<?> copy = temperature.getConstructor(float.class, int.class, String.class, int.class);
        for (String observer : new String[] {
                "com.android.server.display.mode.SkinThermalStatusObserver",
                "com.android.server.display.brightness.clamper.BrightnessThermalModifier$ThermalStatusObserver"}) {
            XposedHelpers.findAndHookMethod(observer, loader, "notifyThrottling", temperature,
                    new XC_MethodHook() {
                        @Override protected void beforeHookedMethod(MethodHookParam param) throws Throwable {
                            Object event = param.args[0];
                            int level = (Integer) status.invoke(event);
                            if ((level == 1 || level == 2) && THERMAL.enabled()) {
                                // Deliver recovery after a severe event. Never mutate the shared HAL sample.
                                param.args[0] = copy.newInstance(value.invoke(event), type.invoke(event),
                                        name.invoke(event), 0);
                            }
                        }
                    });
        }
    }

    // ---------------------------------------------------------------------
    // (a) Block apps from forcing 60Hz via AppRequestObserver.setAppRequest
    // ---------------------------------------------------------------------
    private void hookGlobalRefreshRate(XC_LoadPackage.LoadPackageParam lpparam) {
        try {
            ClassLoader cl = lpparam.classLoader != null ? lpparam.classLoader : ClassLoader.getSystemClassLoader();
            Class<?> observerClass = XposedHelpers.findClass(CLS_APP_REQUEST_OBSERVER, cl);
            Method setAppRequest = XposedHelpers.findMethodExact(observerClass, "setAppRequest",
                    int.class, int.class, float.class, float.class, float.class);
            XposedBridge.hookMethod(setAppRequest, new XC_MethodHook() {
                @Override
                protected void beforeHookedMethod(MethodHookParam param) {
                    try {
                        if (!REFRESH.enabled()) {
                            return;
                        }
                        if (param.args == null || param.args.length < 5) {
                            return;
                        }
                        if (param.args[1] instanceof Integer
                                && ((Integer) param.args[1]).intValue() != 0) {
                            param.args[1] = Integer.valueOf(0);
                        }
                        if (param.args[2] instanceof Number) {
                            float requested = ((Number) param.args[2]).floatValue();
                            if (requested > 0f && requested < 119f) {
                                param.args[2] = Float.valueOf(0f);
                            }
                        }
                        if (param.args[4] instanceof Number) {
                            float maxRange = ((Number) param.args[4]).floatValue();
                            if (maxRange > 0f && maxRange < 119f) {
                                param.args[4] = Float.valueOf(0f);
                            }
                        }
                    } catch (Throwable t) {
                        Log.w(TAG, "setAppRequest rewrite failed: " + t);
                    }
                }
            });
            Log.i(TAG, "Hooked " + CLS_APP_REQUEST_OBSERVER + "#setAppRequest");
        } catch (Throwable t) {
            Log.e(TAG, "Failed to hook AppRequestObserver#setAppRequest: " + t);
        }
    }

    // ---------------------------------------------------------------------
    // (b) Allow downgrade installs (same-signature check untouched in framework)
    // ---------------------------------------------------------------------
    private void hookDowngradeInstall(XC_LoadPackage.LoadPackageParam lpparam) {
        try {
            ClassLoader cl = lpparam.classLoader != null ? lpparam.classLoader : ClassLoader.getSystemClassLoader();
            Class<?> utilsClass = XposedHelpers.findClass(CLS_PMS_UTILS, cl);
            Method isDowngradePermitted = XposedHelpers.findMethodExact(utilsClass, "isDowngradePermitted",
                    int.class, boolean.class);
            XposedBridge.hookMethod(isDowngradePermitted, new XC_MethodHook() {
                @Override
                protected void beforeHookedMethod(MethodHookParam param) {
                    try {
                        if (!DOWNGRADE.enabled()) {
                            return;
                        }
                        param.setResult(Boolean.TRUE);
                    } catch (Throwable t) {
                        Log.w(TAG, "isDowngradePermitted rewrite failed: " + t);
                    }
                }
            });
            Log.i(TAG, "Hooked " + CLS_PMS_UTILS + "#isDowngradePermitted");
        } catch (Throwable t) {
            Log.e(TAG, "Failed to hook PackageManagerServiceUtils#isDowngradePermitted: " + t);
        }
    }

    // ---------------------------------------------------------------------
    // (c) HONOR LBS process-only compatibility shims
    // ---------------------------------------------------------------------
    private void hookHonorLbs(XC_LoadPackage.LoadPackageParam lpparam) {
        try {
            ClassLoader cl = lpparam.classLoader != null ? lpparam.classLoader : ClassLoader.getSystemClassLoader();
            hookL5A(cl);
            hookSystemProperties(cl);
            XposedHelpers.findAndHookMethod("com.hihonor.locatorservice.ability.nlpservice.HnNLPService",
                    cl, "onBind", android.content.Intent.class, new XC_MethodHook() {
                        @Override
                        protected void afterHookedMethod(MethodHookParam param) {
                            Log.i(TAG, "HnNLPService bound=" + (param.getResult() != null));
                        }
                    });
        } catch (Throwable t) {
            Log.e(TAG, "Failed to install HONOR LBS hooks: " + t);
        }
    }

    private void hookL5A(ClassLoader cl) {
        try {
            Class<?> l5a = XposedHelpers.findClass(CLS_L5_A, cl);
            Method d = XposedHelpers.findMethodExact(l5a, "d");
            XposedBridge.hookMethod(d, new XC_MethodHook() {
                @Override
                protected void beforeHookedMethod(MethodHookParam param) {
                    try {
                        if (!LBS.enabled()) {
                            return;
                        }
                        param.setResult(Boolean.TRUE);
                    } catch (Throwable t) {
                        Log.w(TAG, "L5.a#d rewrite failed: " + t);
                    }
                }
            });
            Log.i(TAG, "Hooked " + CLS_L5_A + "#d");
        } catch (Throwable t) {
            Log.e(TAG, "Failed to hook L5.a#d: " + t);
        }
    }

    private void hookSystemProperties(ClassLoader cl) {
        try {
            Class<?> sp = XposedHelpers.findClass(CLS_SYSTEM_PROPERTIES, cl);
            try {
                Method getOne = XposedHelpers.findMethodExact(sp, "get", String.class);
                XposedBridge.hookMethod(getOne, new XC_MethodHook() {
                    @Override
                    protected void beforeHookedMethod(MethodHookParam param) {
                        try {
                            if (param.args.length < 1 || !KEY_MANUFACTURER.equals(param.args[0])) {
                                return;
                            }
                            if (!LBS.enabled()) {
                                return;
                            }
                            param.setResult(VALUE_MANUFACTURER);
                        } catch (Throwable t) {
                            Log.w(TAG, "SystemProperties.get rewrite failed: " + t);
                        }
                    }
                });
                Log.i(TAG, "Hooked " + CLS_SYSTEM_PROPERTIES + "#get(String)");
            } catch (Throwable t) {
                Log.e(TAG, "Failed to hook SystemProperties#get(String): " + t);
            }
            try {
                Method getTwo = XposedHelpers.findMethodExact(sp, "get", String.class, String.class);
                XposedBridge.hookMethod(getTwo, new XC_MethodHook() {
                    @Override
                    protected void beforeHookedMethod(MethodHookParam param) {
                        try {
                            if (param.args.length < 1 || !KEY_MANUFACTURER.equals(param.args[0])) {
                                return;
                            }
                            if (!LBS.enabled()) {
                                return;
                            }
                            param.setResult(VALUE_MANUFACTURER);
                        } catch (Throwable t) {
                            Log.w(TAG, "SystemProperties.get(key, def) rewrite failed: " + t);
                        }
                    }
                });
                Log.i(TAG, "Hooked " + CLS_SYSTEM_PROPERTIES + "#get(String, String)");
            } catch (Throwable t) {
                Log.e(TAG, "Failed to hook SystemProperties#get(String, String): " + t);
            }
        } catch (Throwable t) {
            Log.e(TAG, "Failed to hook SystemProperties: " + t);
        }
    }

    // ---------------------------------------------------------------------
    // (d) Negative-cache missing hwfactoryinterface_hal in HnSystemServer
    // ---------------------------------------------------------------------
    private void hookHonorDeviceInfo(XC_LoadPackage.LoadPackageParam lpparam) {
        try {
            ClassLoader cl = lpparam.classLoader != null ? lpparam.classLoader : ClassLoader.getSystemClassLoader();
            Class<?> serviceClass = XposedHelpers.findClass(CLS_DEVICE_INFO_EX, cl);

            XposedHelpers.findAndHookMethod(serviceClass, "getHwFactoryInterfaceService", new XC_MethodHook() {
                @Override
                protected void beforeHookedMethod(MethodHookParam param) {
                    if (FACTORY_HAL_MISSING.get()) {
                        param.setResult(null);
                    }
                }
            });

            XposedHelpers.findAndHookMethod(serviceClass, "initAidlService", new XC_MethodHook() {
                @Override
                protected void beforeHookedMethod(MethodHookParam param) {
                    if (FACTORY_HAL_MISSING.get()) {
                        param.setResult(null);
                    }
                }

                @Override
                protected void afterHookedMethod(MethodHookParam param) {
                    try {
                        if (XposedHelpers.getObjectField(param.thisObject, "mAidlService") != null) {
                            FACTORY_HAL_MISSING.set(false);
                        }
                    } catch (Throwable t) {
                        Log.w(TAG, "initAidlService field check failed: " + t);
                    }
                }
            });

            XposedHelpers.findAndHookMethod(serviceClass, "initHalService", new XC_MethodHook() {
                @Override
                protected void beforeHookedMethod(MethodHookParam param) {
                    if (FACTORY_HAL_MISSING.get()) {
                        param.setResult(null);
                    }
                }

                @Override
                protected void afterHookedMethod(MethodHookParam param) {
                    try {
                        Object aidl = XposedHelpers.getObjectField(param.thisObject, "mAidlService");
                        Object hal = XposedHelpers.getObjectField(param.thisObject, "mHalService");
                        if (aidl == null && hal == null) {
                            if (FACTORY_HAL_MISSING.compareAndSet(false, true)) {
                                Log.i(TAG, "hwfactoryinterface_hal absent; negative-caching HwDeviceInfoExServiceEx");
                            }
                        } else {
                            FACTORY_HAL_MISSING.set(false);
                        }
                    } catch (Throwable t) {
                        Log.w(TAG, "initHalService field check failed: " + t);
                    }
                }
            });

            XposedHelpers.findAndHookMethod(serviceClass, "getDeviceInfo", int.class, new XC_MethodHook() {
                @Override
                protected void beforeHookedMethod(MethodHookParam param) {
                    if (FACTORY_HAL_MISSING.get()) {
                        param.setResult("");
                    }
                }
            });

            XposedHelpers.findAndHookMethod(serviceClass, "setDeviceInfo", int.class, String.class, new XC_MethodHook() {
                @Override
                protected void beforeHookedMethod(MethodHookParam param) {
                    if (FACTORY_HAL_MISSING.get()) {
                        param.setResult(-1);
                    }
                }
            });

            Class<?> handlerClass = XposedHelpers.findClass(CLS_DEVICE_INFO_HANDLER, cl);
            XposedHelpers.findAndHookMethod(handlerClass, "handleMessage", Message.class, new XC_MethodHook() {
                @Override
                protected void beforeHookedMethod(MethodHookParam param) {
                    if (FACTORY_HAL_MISSING.get()) {
                        param.setResult(null);
                    }
                }
            });

            Log.i(TAG, "Hooked " + CLS_DEVICE_INFO_EX + " negative cache");
        } catch (Throwable t) {
            Log.e(TAG, "Failed to hook HwDeviceInfoExServiceEx: " + t);
        }
    }

    // ---------------------------------------------------------------------
    // (e) Throttle HnChrService telemetry storm when iMonitor device is absent
    // ---------------------------------------------------------------------
    private void hookHonorChr(XC_LoadPackage.LoadPackageParam lpparam) {
        try {
            ClassLoader cl = lpparam.classLoader != null ? lpparam.classLoader : ClassLoader.getSystemClassLoader();
            Class<?> monitorClass = XposedHelpers.findClass(CLS_MONITOR_LOG_MANAGER, cl);
            Class<?> eventStreamClass = XposedHelpers.findClass(CLS_IMONITOR_EVENT_STREAM, cl);
            XposedHelpers.findAndHookMethod(monitorClass, "uploadToImonitor", eventStreamClass, new XC_MethodHook() {
                @Override
                protected void afterHookedMethod(MethodHookParam param) {
                    if (param.args == null || param.args.length < 1 || param.args[0] == null) {
                        return;
                    }
                    Object result = param.getResult();
                    if (Boolean.FALSE.equals(result)) {
                        long now = SystemClock.elapsedRealtime();
                        CHR_LAST_MSG1_MS.set(now);
                        CHR_LAST_MSG2_MS.set(now);
                        if (CHR_IMONITOR_MISSING.compareAndSet(false, true)) {
                            Log.i(TAG, "iMonitor unavailable; throttling ProtocolLogManager telemetry to 60s");
                        }
                    } else if (Boolean.TRUE.equals(result)) {
                        CHR_IMONITOR_MISSING.set(false);
                    }
                }
            });

            Class<?> protocolClass = XposedHelpers.findClass(CLS_PROTOCOL_LOG_MANAGER, cl);
            XposedHelpers.findAndHookMethod(protocolClass, "handleMessage", Message.class, new XC_MethodHook() {
                @Override
                protected void beforeHookedMethod(MethodHookParam param) {
                    if (!CHR_IMONITOR_MISSING.get()) {
                        return;
                    }
                    if (param.args == null || param.args.length < 1 || !(param.args[0] instanceof Message)) {
                        return;
                    }
                    int what = ((Message) param.args[0]).what;
                    AtomicLong tracker;
                    if (what == 1) {
                        tracker = CHR_LAST_MSG1_MS;
                    } else if (what == 2) {
                        tracker = CHR_LAST_MSG2_MS;
                    } else {
                        return;
                    }
                    long now = SystemClock.elapsedRealtime();
                    long last = tracker.get();
                    if (now - last < CHR_RETRY_INTERVAL_MS || !tracker.compareAndSet(last, now)) {
                        param.setResult(null);
                    }
                }
            });

            Log.i(TAG, "Hooked " + CLS_PROTOCOL_LOG_MANAGER + " iMonitor throttle");
        } catch (Throwable t) {
            Log.e(TAG, "Failed to hook HnChrService telemetry throttle: " + t);
        }
    }
}
