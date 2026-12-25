package cn.syhx.tsmcompat;

import android.os.Build;
import android.app.AndroidAppHelper;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import java.io.File;
import de.robv.android.xposed.IXposedHookLoadPackage;
import de.robv.android.xposed.IXposedHookZygoteInit;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XC_MethodReplacement;
import de.robv.android.xposed.XposedBridge;
import de.robv.android.xposed.XposedHelpers;
import de.robv.android.xposed.callbacks.XC_LoadPackage;

/** Author: 烁云辉霞. Keeps the original TSM APK in its own application UID. */
public final class IsolationEntry implements IXposedHookLoadPackage, IXposedHookZygoteInit {
    private static final String PACKAGE = "com.miui.tsmclient";
    private static String modulePath = "/system/framework/marblehook/wallet-compat.apk";

    @Override
    public void initZygote(StartupParam param) {
        if (param.modulePath != null) modulePath = param.modulePath;
    }

    @Override
    public void handleLoadPackage(XC_LoadPackage.LoadPackageParam param) {
        if ("com.android.se".equals(param.packageName)) {
            // Xiaomi sends this notification to CURRENT. Use the local user only when foreground.
            XposedHelpers.findAndHookMethod("com.android.se.Terminal", param.classLoader,
                    "sendStateChangedBroadcast", boolean.class, new XC_MethodHook() {
                        @Override protected void beforeHookedMethod(MethodHookParam call) {
                            Context context = (Context) XposedHelpers.getObjectField(call.thisObject, "mContext");
                            if (context.checkSelfPermission("android.permission.INTERACT_ACROSS_USERS_FULL") == 0) return;
                            if (context.getSystemService(android.os.UserManager.class).isUserForeground()) {
                                String reader = (String) XposedHelpers.getObjectField(call.thisObject, "mName");
                                context.sendBroadcast(new Intent("android.se.omapi.action.SECURE_ELEMENT_STATE_CHANGED")
                                        .setFlags(0x40000000)
                                        .putExtra("android.se.omapi.extra.READER_NAME", reader)
                                        .putExtra("android.se.omapi.extra.READER_STATE", (boolean) call.args[0]));
                            }
                            call.setResult(null);
                        }
                    });
            XposedHelpers.findAndHookMethod("com.android.se.SecureElementService", param.classLoader,
                    "onCreate", new XC_MethodHook() {
                        @Override protected void afterHookedMethod(MethodHookParam call) {
                            XposedBridge.log("[SYHX-SE] service created=" + !call.hasThrowable());
                        }
                    });
            return;
        }
        if ("com.xiaomi.account".equals(param.packageName)) {
            AccountVisibilityCompat.install();
            return;
        }
        if (PACKAGE.equals(param.packageName)) {
            if (param.appInfo == null || !"/system/priv-app/SyhxMiuiTSM/MITSMClient.apk".equals(
                    param.appInfo.sourceDir)) return;
            try {
                if (!PinnedApk.matches(new File(param.appInfo.sourceDir))) return;
            } catch (Exception failure) {
                XposedBridge.log("[SYHX-TsmIsolation] Cannot verify original TSM APK");
                return;
            }
            try {
                if (modulePath != null) XposedHelpers.callMethod(param.classLoader, "addDexPath", modulePath);
            } catch (Throwable failure) {
                XposedBridge.log("[SYHX-TsmIsolation] Classpath adapter unavailable: " + failure.getClass().getName());
            }
            try {
                SystemPropertyCompat.install(param.classLoader);
            } catch (Throwable failure) {
                XposedBridge.log("[SYHX-TsmIsolation] Property adapter unavailable: " + failure.getClass().getName());
            }
            try {
                DeviceIdentityCompat.install(param.classLoader);
            } catch (Throwable failure) {
                XposedBridge.log("[SYHX-TsmIsolation] Identity adapter unavailable: " + failure.getClass().getName());
            }
            XposedHelpers.findAndHookMethod("com.miui.tsmclient.util.w0", param.classLoader,
                    "y", XC_MethodReplacement.returnConstant(Boolean.FALSE));
            XposedHelpers.findAndHookMethod("com.miui.tsmclient.util.p3", param.classLoader,
                    "f", "androidx.fragment.app.Fragment", int.class,
                    "com.miui.tsmclient.util.p3$a", android.os.Bundle.class, new XC_MethodHook() {
                        @Override protected void beforeHookedMethod(MethodHookParam call) {
                            call.args[1] = Math.max(8, (Integer) call.args[1]);
                        }
                    });
            try {
                NfcRouteCompat.install(param.classLoader);
                // Honor exposes the built-in reader as eSE. Keep Xiaomi's eSE1 when present.
                XposedHelpers.findAndHookMethod("com.tsmclient.smartcard.terminal.SPISmartMxTerminal",
                        param.classLoader, "internalConnect", new XC_MethodHook() {
                            @Override protected void afterHookedMethod(MethodHookParam call) {
                                if (call.hasThrowable() || !"eSE1".equals(
                                        XposedHelpers.getObjectField(call.thisObject, "mTerminalName"))) return;
                                android.se.omapi.SEService service = (android.se.omapi.SEService)
                                        XposedHelpers.getObjectField(call.thisObject, "mSEService");
                                android.se.omapi.Reader alias = null;
                                for (android.se.omapi.Reader reader : service.getReaders()) {
                                    if ("eSE1".equals(reader.getName())) return;
                                    if ("eSE".equals(reader.getName())) alias = reader;
                                }
                                if (alias != null) {
                                    XposedHelpers.setObjectField(call.thisObject, "mReader", alias);
                                    XposedBridge.log("[SYHX-NfcRoute] Using system reader eSE");
                                }
                            }
                        });
            } catch (Throwable failure) {
                XposedBridge.log("[SYHX-TsmIsolation] Route adapter unavailable: " + failure.getClass().getName());
            }
            try {
                XposedHelpers.findAndHookMethod("com.miui.tsmclient.util.p3", param.classLoader,
                        "b", Intent.class, int.class, new XC_MethodHook() {
                            @Override
                            protected void beforeHookedMethod(MethodHookParam call) {
                                Intent intent = (Intent) call.args[0];
                                if (intent == null) return;
                                String action = intent.getAction();
                                if (!"miui.intent.action.CTA_DECLARE".equals(action)
                                        && !"miui.intent.action.SYSTEM_PERMISSION_DECLARE_NEW".equals(action)) return;
                                Context context = AndroidAppHelper.currentApplication();
                                if (context != null && intent.resolveActivity(context.getPackageManager()) == null) {
                                    intent.setPackage(null);
                                    intent.setComponent(new ComponentName("cn.syhx.walletcompat",
                                            "cn.syhx.tsmcompat.ConsentActivity"));
                                }
                            }
                        });
            } catch (Throwable failure) {
                XposedBridge.log("[SYHX-TsmIsolation] Consent adapter unavailable: " + failure.getClass().getName());
            }
            return;
        }
        if (!"android".equals(param.packageName) || !("android".equals(param.processName) || "system_server".equals(param.processName))
                || Build.VERSION.SDK_INT != 37) return;
        try {
            PowerShortcutCompat.install(param.classLoader);
        } catch (Throwable failure) {
            XposedBridge.log("[SYHX-TsmIsolation] Power adapter unavailable: " + failure.getClass().getName());
        }
        try {
            XposedHelpers.findAndHookMethod("com.android.server.pm.InstallPackageHelper", param.classLoader,
                    "prepareInitialScanRequest",
                    "com.android.internal.pm.parsing.pkg.ParsedPackage", int.class, int.class,
                    "android.os.UserHandle", String.class, "com.android.server.pm.InstallSource",
                    new XC_MethodHook() {
                        @Override
                        protected void beforeHookedMethod(MethodHookParam call) {
                            Object parsed = call.args[0];
                            try {
                                String name = (String) XposedHelpers.callMethod(parsed, "getPackageName");
                                if (!PACKAGE.equals(name)) return;
                                Object sharedUid = XposedHelpers.callMethod(parsed, "getSharedUserId");

                                String path = (String) XposedHelpers.callMethod(parsed, "getBaseApkPath");
                                if (!PinnedApk.isolate(name, sharedUid, new File(path))) {
                                    XposedBridge.log("[SYHX-TsmIsolation] Package identity differs; normal package policy retained");
                                    return;
                                }
                                XposedHelpers.callMethod(parsed, "setSharedUserId",
                                        new Class<?>[] {String.class}, new Object[] {null});
                                java.util.Set<?> requested = (java.util.Set<?>) XposedHelpers.callMethod(parsed, "getRequestedPermissions");
                                if (requested.contains("com.miui.permission.ACCESS_ESE")
                                        && !requested.contains("android.permission.NFC_PREFERRED_PAYMENT_INFO")) {
                                    Object permission = XposedHelpers.newInstance(XposedHelpers.findClass(
                                            "com.android.internal.pm.pkg.component.ParsedUsesPermissionImpl", param.classLoader),
                                            "android.permission.NFC_PREFERRED_PAYMENT_INFO", 0, 0,
                                            java.util.Collections.emptySet(), java.util.Collections.emptySet());
                                    XposedHelpers.callMethod(parsed, "addUsesPermission", permission);
                                }
                                XposedBridge.log("[SYHX-TsmIsolation] Pinned original TSM will use a separate application UID");
                            } catch (Throwable failure) {
                                XposedBridge.log("[SYHX-TsmIsolation] Isolation unavailable: " + failure.getClass().getName());
                            }
                        }
                    });
            XposedBridge.log("[SYHX-TsmIsolation] API 37 package scan hook installed");
        } catch (Throwable failure) {
            XposedBridge.log("[SYHX-TsmIsolation] Hook unavailable: " + failure.getClass().getName());
        }
    }

}
