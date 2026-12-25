package cn.syhx.accountcompat;

import android.content.Intent;
import android.content.Context;
import android.os.Build;
import android.provider.Settings;
import de.robv.android.xposed.IXposedHookLoadPackage;
import de.robv.android.xposed.IXposedHookZygoteInit;
import de.robv.android.xposed.XposedBridge;
import de.robv.android.xposed.XposedHelpers;
import de.robv.android.xposed.XC_MethodReplacement;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.callbacks.XC_LoadPackage;

/** Author: 烁云辉霞. Supplies ROM classes only to the Xiaomi Account class loader. */
public final class FrameworkEntry implements IXposedHookZygoteInit, IXposedHookLoadPackage {
    private static String modulePath = "/system/framework/marblehook/wallet-compat.apk";

    @Override
    public void initZygote(StartupParam param) {
        if (param.modulePath != null) modulePath = param.modulePath;
    }

    @Override
    public void handleLoadPackage(XC_LoadPackage.LoadPackageParam param) {
        if (!"com.xiaomi.account".equals(param.packageName)) return;
        try {
            if (modulePath == null) throw new IllegalStateException("Missing module path");
            XposedHelpers.callMethod(param.classLoader, "addDexPath", modulePath);
            try {
                Class.forName("miui.cloud.os.SystemProperties", true, param.classLoader);
                XposedBridge.log("[SYHX-AccountCompat] Cloud SystemProperties class resolved");
            } catch (Throwable missingCloudClass) {
                XposedBridge.log("[SYHX-AccountCompat] Cloud class unavailable: " + missingCloudClass.getClass().getName());
            }
            Class.forName("miui.os.Build", true, param.classLoader);
            XposedHelpers.findAndHookMethod("com.xiaomi.account.utils.FidSignerImpl", param.classLoader,
                    "canSign", new XC_MethodHook() {
                        @Override protected void beforeHookedMethod(MethodHookParam call) {
                            Class<?> manager = XposedHelpers.findClass("android.os.ServiceManager", null);
                            Object service = XposedHelpers.callStaticMethod(manager, "checkService", "miui.sedc");
                            if (service == null) call.setResult(false);
                        }
                    });
            XposedHelpers.findAndHookMethod("com.xiaomi.account.utils.MiuiBuild",
                    param.classLoader, "getMiuiVersionCode", new XC_MethodHook() {
                        @Override
                        protected void afterHookedMethod(MethodHookParam call) {
                            // A non-MIUI host has no MIUI version code; keep valid versions intact.
                            if (call.getThrowable() instanceof NumberFormatException) call.setResult(0);
                        }
                    });
            if (XposedHelpers.findClassIfExists("android.telephony.TelephonyBaseProxy", param.classLoader) == null) {
                XposedHelpers.findAndHookMethod("com.xiaomi.account.utils.MiuiSettings", param.classLoader,
                        "getDeviceName", Context.class, new XC_MethodReplacement() {
                            @Override
                            protected Object replaceHookedMethod(MethodHookParam call) {
                                Context context = (Context) call.args[0];
                                String name = Settings.Global.getString(context.getContentResolver(), "device_name");
                                return name == null || name.isEmpty() ? Build.MODEL : name;
                            }
                        });
                for (String manager : new String[] {"TelephonyManager", "SubscriptionManager"}) {
                XposedHelpers.findAndHookMethod("miui.telephony." + manager, param.classLoader,
                        "getDefault", new XC_MethodReplacement() {
                            private Object androidImplementation;

                            @Override
                            protected synchronized Object replaceHookedMethod(MethodHookParam call) {
                                if (androidImplementation == null) {
                                    Class<?> implementation = XposedHelpers.findClass(
                                            "com.miui.internal.telephony." + manager + "AndroidImpl", param.classLoader);
                                    androidImplementation = XposedHelpers.callStaticMethod(implementation, "getDefault");
                                }
                                return androidImplementation;
                            }
                        });
                }
            }
            try {
                Intent.class.getMethod("getMiuiFlags");
            } catch (NoSuchMethodException absentOnHost) {
                // MagicOS has no MIUI split-window flags. Standard Intent flags are untouched.
                XposedHelpers.findAndHookMethod("com.xiaomi.account.utils.MiuiIntent",
                        param.classLoader, "getMiuiFlags", Intent.class,
                        XC_MethodReplacement.returnConstant(0));
            }
            XposedBridge.log("[SYHX-AccountCompat] Original MIUI framework loaded: " + param.processName);
        } catch (Throwable error) {
            XposedBridge.log("[SYHX-AccountCompat] Framework load failed: " + error.getClass().getName());
        }
    }
}

