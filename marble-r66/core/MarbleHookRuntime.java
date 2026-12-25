package cn.syhx.marblehook.core;

import cn.syhx.marblehook.Scope;
import android.app.Application;
import android.app.Instrumentation;
import android.content.Context;
import android.content.pm.ApplicationInfo;
import android.util.Log;

import dalvik.system.PathClassLoader;
import de.robv.android.xposed.IXposedHookLoadPackage;
import de.robv.android.xposed.IXposedHookZygoteInit;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedHelpers;
import de.robv.android.xposed.callbacks.XC_LoadPackage;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.lang.reflect.Constructor;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Member;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;

public final class MarbleHookRuntime {
    private static final String TAG = "MarbleHookRuntime";
    private static final String MODULES_DIR = "/system/etc/marblehook/modules.d";
    private static final String ALLOWED_DEX_PREFIX = "/system/framework/marblehook/";

    private static final ConcurrentHashMap<Member, Hooker> HOOKERS = new ConcurrentHashMap<>();
    private static final Set<String> DISPATCHED = Collections.newSetFromMap(new ConcurrentHashMap<String, Boolean>());
    private static final Method CALLBACK_METHOD;
    private static final ConcurrentHashMap<ClassLoader, String> MODULE_IDS = new ConcurrentHashMap<>();
    private static volatile Application application;

    public static Application currentApplication() {
        return application;
    }

    // Process-local diagnostics only. Never use this property for authorization.
    private static void publishStatus() {
        Set<String> active = new java.util.TreeSet<>();
        for (Hooker hook : HOOKERS.values()) {
            if (hook.backup == null) continue;
            for (XC_MethodHook callback : hook.callbacks) {
                String module = MODULE_IDS.get(callback.getClass().getClassLoader());
                active.add(module == null ? "core" : module);
            }
        }
        String state = "pid=" + android.os.Process.myPid() + " hooks=" + active;
        System.setProperty("cn.syhx.marblehook.status", state);
        Log.i(TAG, state);
    }

    static {
        try {
            CALLBACK_METHOD = Hooker.class.getDeclaredMethod("callback", Object[].class);
            CALLBACK_METHOD.setAccessible(true);
        } catch (NoSuchMethodException e) {
            throw new ExceptionInInitializerError(e);
        }
    }

    private static native Method nativeHookMethod(Member target, Object hooker, Method callback);
    private static native boolean nativeUnhookMethod(Member target);
    private static native boolean nativeDeoptimize(Member target);

    private MarbleHookRuntime() {
    }

    public static final class ModuleSpec {
        public final String id;
        public final String dexPath;
        public final String primaryApkPath;
        public final String nativeLibDir;
        public final List<String> entries;
        public final Set<String> scopes;
        public final boolean defaultScope;
        public final boolean userModule;

        public ModuleSpec(String id, String dexPath, List<String> entries, Set<String> scopes, boolean defaultScope) {
            this(id, dexPath, dexPath, null, entries, scopes, defaultScope, false);
        }

        public ModuleSpec(String id, String dexPath, String primaryApkPath, String nativeLibDir,
                          List<String> entries, Set<String> scopes, boolean defaultScope, boolean userModule) {
            this.id = id;
            this.dexPath = dexPath;
            this.primaryApkPath = primaryApkPath != null ? primaryApkPath : dexPath;
            this.nativeLibDir = nativeLibDir;
            this.entries = entries;
            this.scopes = scopes;
            this.defaultScope = defaultScope;
            this.userModule = userModule;
        }

        public boolean matches(String pkgName, String procName) {
            if (!userModule && scopes.contains("*")) return true;
            if (pkgName != null && scopes.contains(pkgName)) return true;
            if (procName != null && scopes.contains(procName)) return true;
            if (procName != null) {
                int idx = procName.indexOf(':');
                if (idx > 0 && scopes.contains(procName.substring(0, idx))) return true;
            }
            return false;
        }
    }

    public static final class Hooker {
        final Member target;
        final boolean isStatic;
        volatile Method backup;
        final CopyOnWriteArrayList<XC_MethodHook> callbacks = new CopyOnWriteArrayList<>();

        Hooker(Member target) {
            this.target = target;
            this.isStatic = Modifier.isStatic(target.getModifiers());
        }

        void addCallback(XC_MethodHook cb) {
            synchronized (callbacks) {
                List<XC_MethodHook> list = new ArrayList<>(callbacks);
                list.add(cb);
                list.sort(Comparator.comparingInt((XC_MethodHook c) -> c.priority).reversed());
                callbacks.clear();
                callbacks.addAll(list);
            }
        }

        public Object callback(Object[] rawArgs) throws Throwable {
            Object thisObject;
            Object[] args;
            if (isStatic) {
                thisObject = null;
                args = rawArgs == null ? new Object[0] : rawArgs;
            } else {
                thisObject = (rawArgs != null && rawArgs.length > 0) ? rawArgs[0] : null;
                if (rawArgs == null || rawArgs.length <= 1) {
                    args = new Object[0];
                } else {
                    args = Arrays.copyOfRange(rawArgs, 1, rawArgs.length);
                }
            }

            List<XC_MethodHook> snapshot = new ArrayList<>(callbacks);
            if (snapshot.isEmpty()) {
                return invokeBackup(thisObject, args);
            }

            XC_MethodHook.MethodHookParam param = new XC_MethodHook.MethodHookParam();
            param.method = target;
            param.thisObject = thisObject;
            param.args = args;

            int beforeIdx = 0;
            for (; beforeIdx < snapshot.size(); beforeIdx++) {
                try {
                    snapshot.get(beforeIdx).dispatchBefore(param);
                } catch (Throwable t) {
                    Log.e(TAG, "beforeHookedMethod error in " + target, t);
                    param.setResult(null);
                    param.returnEarly = false;
                    continue;
                }
                if (param.returnEarly) {
                    beforeIdx++;
                    break;
                }
            }

            if (!param.returnEarly) {
                try {
                    param.setResult(invokeBackup(param.thisObject, param.args));
                } catch (Throwable t) {
                    param.setThrowable(t);
                }
            }

            for (int afterIdx = beforeIdx - 1; afterIdx >= 0; afterIdx--) {
                Object lastResult = param.getResult();
                Throwable lastThrowable = param.getThrowable();
                try {
                    snapshot.get(afterIdx).dispatchAfter(param);
                } catch (Throwable t) {
                    Log.e(TAG, "afterHookedMethod error in " + target, t);
                    if (lastThrowable != null) {
                        param.setThrowable(lastThrowable);
                    } else {
                        param.setResult(lastResult);
                    }
                }
            }

            if (param.hasThrowable()) {
                sneakyThrow(param.getThrowable());
            }
            return param.getResult();
        }

        Object invokeBackup(Object thisObject, Object[] args) throws Throwable {
            Method b = this.backup;
            if (b == null) {
                throw new IllegalStateException("LSPlant backup missing for " + target);
            }
            try {
                return b.invoke(thisObject, args);
            } catch (InvocationTargetException e) {
                Throwable cause = e.getTargetException();
                throw (cause != null) ? cause : e;
            }
        }
    }

    @SuppressWarnings("unchecked")
    private static <E extends Throwable> void sneakyThrow(Throwable e) throws E {
        throw (E) e;
    }

    public static XC_MethodHook.Unhook hookMethod(Member member, XC_MethodHook callback) {
        Hooker hooker = HOOKERS.get(member);
        if (hooker == null) {
            Hooker created = new Hooker(member);
            Hooker existing = HOOKERS.putIfAbsent(member, created);
            if (existing == null) {
                try {
                    Method backup = nativeHookMethod(member, created, CALLBACK_METHOD);
                    if (backup == null) {
                        throw new IllegalStateException("LSPlant hook failed for " + member);
                    }
                    backup.setAccessible(true);
                    created.backup = backup;
                } catch (Throwable t) {
                    HOOKERS.remove(member, created);
                    throw t;
                }
                hooker = created;
            } else {
                hooker = existing;
            }
        }
        hooker.addCallback(callback);
        publishStatus();
        return callback.new Unhook(member);
    }

    public static void unhookMethod(Member member, XC_MethodHook callback) {
        Hooker hooker = HOOKERS.get(member);
        if (hooker != null) {
            hooker.callbacks.remove(callback);
            publishStatus();
        }
    }

    public static Object invokeOriginalMethod(Member member, Object thisObject, Object[] args)
            throws IllegalAccessException, IllegalArgumentException, InvocationTargetException {
        Hooker hooker = HOOKERS.get(member);
        if (hooker != null && hooker.backup != null) {
            return hooker.backup.invoke(thisObject, args);
        }
        if (member instanceof Method) {
            Method m = (Method) member;
            m.setAccessible(true);
            return m.invoke(thisObject, args);
        }
        if (member instanceof Constructor<?>) {
            throw new IllegalArgumentException("Original constructor backup missing: " + member);
        }
        throw new IllegalArgumentException("Cannot invoke original member: " + member);
    }

    private static String readUtf8(File file) throws Exception {
        try (FileInputStream fis = new FileInputStream(file);
             ByteArrayOutputStream bos = new ByteArrayOutputStream()) {
            byte[] buf = new byte[4096];
            int n;
            while ((n = fis.read(buf)) > 0) {
                bos.write(buf, 0, n);
            }
            return bos.toString(StandardCharsets.UTF_8.name());
        }
    }

    public static List<ModuleSpec> loadSystemModules() {
        List<ModuleSpec> result = new ArrayList<>();
        File dir = new File(MODULES_DIR);
        File[] files = dir.listFiles();
        if (files == null) return result;
        Arrays.sort(files, Comparator.comparing(File::getName));
        for (File f : files) {
            if (!f.isFile() || !f.getName().endsWith(".json")) continue;
            try {
                JSONObject obj = new JSONObject(readUtf8(f));
                if (!obj.optBoolean("enabled", true)) continue;
                String id = obj.optString("id", f.getName());
                String dex = obj.optString("dex", "");
                // Security gate: system configs only load from read-only /system/framework/marblehook/.
                if (!dex.startsWith(ALLOWED_DEX_PREFIX) || dex.contains("..")) {
                    Log.w(TAG, "Rejected module outside read-only system dir: " + dex);
                    continue;
                }
                if (!new File(dex).isFile()) {
                    Log.w(TAG, "Module file missing: " + dex);
                    continue;
                }
                List<String> entries = new ArrayList<>();
                JSONArray entriesArr = obj.optJSONArray("entries");
                if (entriesArr != null) {
                    for (int i = 0; i < entriesArr.length(); i++) {
                        String e = entriesArr.optString(i, "").trim();
                        if (!e.isEmpty()) entries.add(e);
                    }
                }
                String singleEntry = obj.optString("entry", "").trim();
                if (!singleEntry.isEmpty() && !entries.contains(singleEntry)) {
                    entries.add(singleEntry);
                }
                Set<String> scopes = new HashSet<>();
                JSONArray scopesArr = obj.optJSONArray("scopes");
                if (scopesArr != null) {
                    for (int i = 0; i < scopesArr.length(); i++) {
                        String s = scopesArr.optString(i, "").trim();
                        if (!s.isEmpty()) scopes.add(s);
                    }
                }
                if (!entries.isEmpty() && !scopes.isEmpty()) {
                    result.add(new ModuleSpec(id, dex, entries, scopes, obj.optBoolean("defaultScope", true)));
                }
            } catch (Throwable t) {
                Log.e(TAG, "Failed to parse module config " + f.getName(), t);
            }
        }
        return result;
    }

    public static List<ModuleSpec> parseUserModules(String userModulesJson) {
        List<ModuleSpec> result = new ArrayList<>();
        if (userModulesJson == null || userModulesJson.trim().isEmpty()) return result;
        try {
            JSONArray array = new JSONArray(userModulesJson);
            for (int i = 0; i < array.length(); i++) {
                JSONObject obj = array.optJSONObject(i);
                if (obj == null) continue;
                String id = obj.optString("id", "").trim();
                String apk = obj.optString("apk", "").trim();
                if (!Scope.isValidPackageName(id) || "android".equals(id)) continue;
                if (!Scope.isAllowedModulePath(apk) || !new File(apk).isFile()) {
                    Log.w(TAG, "Rejected user module APK: " + id + " path=" + apk);
                    continue;
                }
                StringBuilder dexBuilder = new StringBuilder(apk);
                JSONArray splits = obj.optJSONArray("splits");
                boolean badSplit = false;
                if (splits != null) {
                    for (int j = 0; j < splits.length(); j++) {
                        String split = splits.optString(j, "").trim();
                        if (split.isEmpty()) continue;
                        if (!Scope.isAllowedModulePath(split) || !new File(split).isFile()) {
                            badSplit = true;
                            break;
                        }
                        dexBuilder.append(File.pathSeparatorChar).append(split);
                    }
                }
                if (badSplit) continue;
                String nativeLibDir = obj.optString("nativeLibDir", "").trim();
                if (nativeLibDir.isEmpty() || !Scope.isAllowedModulePath(nativeLibDir)
                        || !new File(nativeLibDir).isDirectory()) {
                    nativeLibDir = null;
                }
                List<String> entries = new ArrayList<>();
                JSONArray entriesArr = obj.optJSONArray("entries");
                if (entriesArr != null) {
                    for (int j = 0; j < entriesArr.length(); j++) {
                        String e = entriesArr.optString(j, "").trim();
                        if (e.matches("[a-zA-Z_$][a-zA-Z0-9_$.]*") && !entries.contains(e)) {
                            entries.add(e);
                        }
                    }
                }
                Set<String> scopes = new HashSet<>();
                JSONArray scopesArr = obj.optJSONArray("scopes");
                if (scopesArr != null) {
                    for (int j = 0; j < scopesArr.length(); j++) {
                        String s = scopesArr.optString(j, "").trim();
                        if (Scope.isValidPackageName(s)) {
                            scopes.add(s);
                        }
                    }
                }
                if (!entries.isEmpty() && !scopes.isEmpty()) {
                    result.add(new ModuleSpec(id, dexBuilder.toString(), apk, nativeLibDir,
                            entries, scopes, false, true));
                }
            }
        } catch (Throwable t) {
            Log.e(TAG, "Failed to parse user modules payload", t);
        }
        return result;
    }

    private static ClassLoader createModuleClassLoader(ModuleSpec mod, ClassLoader parent) {
        if (mod.nativeLibDir != null) {
            return new PathClassLoader(mod.dexPath, mod.nativeLibDir, parent);
        }
        return new PathClassLoader(mod.dexPath, parent);
    }

    private static void dispatchModules(List<ModuleSpec> modules, String pkgName, String procName,
                                        ClassLoader appClassLoader, ApplicationInfo appInfo,
                                        Context context) {
        boolean isSystemServer = context == null;
        ClassLoader coreCl = MarbleHookRuntime.class.getClassLoader();
        for (ModuleSpec mod : modules) {
            if (!mod.matches(pkgName, procName)) continue;
            if (!mod.userModule) {
                // This process starts before unlock. Disabling the local broadcast
                // adapter puts Xiaomi's SE service back into a crash loop.
                if (context != null && !Scope.fixed(mod.id, pkgName)
                        && android.provider.Settings.Global.getInt(context.getContentResolver(),
                        Scope.key(mod.id, pkgName), mod.defaultScope ? 1 : 0) == 0) continue;
                // Optional system registrations require the identical installed app.
                if (!mod.defaultScope) {
                    if (context == null || !pkgName.equals(procName) || !mod.scopes.contains(pkgName)) continue;
                    try {
                        ApplicationInfo app = context.getPackageManager().getApplicationInfo(mod.id, 0);
                        if (!app.enabled || app.splitPublicSourceDirs != null && app.splitPublicSourceDirs.length > 0
                                || !Scope.sameApk(new File(app.publicSourceDir), new File(mod.dexPath))) continue;
                    } catch (android.content.pm.PackageManager.NameNotFoundException | java.io.IOException | SecurityException unavailable) {
                        continue;
                    }
                }
            }
            String key = (mod.userModule ? "user:" : "sys:") + mod.id + "|" + pkgName;
            if (!DISPATCHED.add(key)) continue;
            try {
                ClassLoader modCl = createModuleClassLoader(mod, coreCl);
                MODULE_IDS.put(modCl, mod.id);
                IXposedHookZygoteInit.StartupParam sp = new IXposedHookZygoteInit.StartupParam();
                sp.modulePath = mod.primaryApkPath;
                sp.startsSystemServer = isSystemServer;

                XC_LoadPackage.LoadPackageParam lpp = new XC_LoadPackage.LoadPackageParam();
                lpp.packageName = pkgName;
                lpp.processName = procName;
                lpp.classLoader = appClassLoader;
                lpp.appInfo = appInfo;
                lpp.isFirstApplication = true;

                for (String entryName : mod.entries) {
                    try {
                        Class<?> entryCls = modCl.loadClass(entryName);
                        Object instance = entryCls.getDeclaredConstructor().newInstance();
                        boolean handled = false;
                        if (instance instanceof IXposedHookZygoteInit) {
                            ((IXposedHookZygoteInit) instance).initZygote(sp);
                            handled = true;
                        }
                        if (instance instanceof IXposedHookLoadPackage) {
                            ((IXposedHookLoadPackage) instance).handleLoadPackage(lpp);
                            handled = true;
                        }
                        if (handled) {
                            Log.i(TAG, "Loaded " + (mod.userModule ? "user" : "system")
                                    + " module " + mod.id + " (" + entryName + ") for " + pkgName);
                        } else {
                            Log.w(TAG, "Skipped non-legacy Xposed entry " + mod.id + " / " + entryName);
                        }
                    } catch (Throwable t) {
                        Log.e(TAG, "Module entry failed: " + mod.id + " / " + entryName, t);
                    }
                }
            } catch (Throwable t) {
                Log.e(TAG, "Module load failed: " + mod.id, t);
            }
        }
    }

    public static void bootstrap(final String processName, final boolean isSystemServer) {
        bootstrap(processName, isSystemServer, null);
    }

    public static void bootstrap(final String processName, final boolean isSystemServer,
                                 final String userModulesJson) {
        try {
            final List<ModuleSpec> modules = new ArrayList<>(loadSystemModules());
            modules.addAll(parseUserModules(userModulesJson));
            if (modules.isEmpty()) {
                Log.i(TAG, "No enabled modules found for " + processName);
                return;
            }
            if (isSystemServer) {
                // Hook RuntimeInit.findStaticMain BEFORE SystemServer.main() and BEFORE PackageManagerService scan.
                XposedHelpers.findAndHookMethod(
                        "com.android.internal.os.RuntimeInit",
                        ClassLoader.getSystemClassLoader(),
                        "findStaticMain",
                        String.class,
                        String[].class,
                        ClassLoader.class,
                        new XC_MethodHook(XC_MethodHook.PRIORITY_HIGHEST) {
                            @Override
                            protected void beforeHookedMethod(MethodHookParam param) {
                                String clsName = (String) param.args[0];
                                ClassLoader serverCl = (ClassLoader) param.args[2];
                                if ("com.android.server.SystemServer".equals(clsName) && serverCl != null) {
                                    dispatchModules(modules, "android", "android", serverCl, null, null);
                                }
                            }
                        });
                Log.i(TAG, "Armed system_server early hook (RuntimeInit.findStaticMain)");
            } else {
                // API 37 LoadedApk calls this public overload before attaching the Application.
                XposedHelpers.findAndHookMethod(Instrumentation.class, "newApplication",
                        ClassLoader.class, String.class, Context.class,
                        new XC_MethodHook(XC_MethodHook.PRIORITY_HIGHEST) {
                            @Override
                            protected void beforeHookedMethod(MethodHookParam param) {
                                Context context = (Context) param.args[2];
                                dispatchModules(modules, context.getPackageName(), processName,
                                        (ClassLoader) param.args[0], context.getApplicationInfo(), context);
                            }

                            @Override
                            protected void afterHookedMethod(MethodHookParam param) {
                                if (application == null) application = (Application) param.getResult();
                            }
                        });
                Log.i(TAG, "Armed Instrumentation.newApplication for " + processName);
            }
        } catch (Throwable t) {
            Log.e(TAG, "MarbleHook bootstrap error in " + processName, t);
        }
    }
}
