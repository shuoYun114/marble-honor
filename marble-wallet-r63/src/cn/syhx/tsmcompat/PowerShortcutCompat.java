package cn.syhx.tsmcompat;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.provider.Settings;
import android.os.Handler;
import java.io.File;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedBridge;
import de.robv.android.xposed.XposedHelpers;

/** Author: 烁云辉霞. Maps the native power shortcut target; retains native key and lock handling. */
final class PowerShortcutCompat {
    private static final String PACKAGE = "com.miui.tsmclient";
    private static final String ENABLED = "syhx_tsm_power_shortcut";
    private static final ThreadLocal<Boolean> doublePress = new ThreadLocal<>();
    private static String verifiedPath;
    private static long verifiedModified;
    private static long verifiedLength;
    private static boolean verified;

    static void install(ClassLoader loader) {
        XposedHelpers.findAndHookMethod("com.android.server.policy.PhoneWindowManager", loader,
                "powerPress", long.class, int.class, int.class, boolean.class, new XC_MethodHook() {
            @Override protected void beforeHookedMethod(MethodHookParam call) {
                doublePress.set((Integer) call.args[1] == 2);
            }
            @Override protected void afterHookedMethod(MethodHookParam call) {
                doublePress.remove();
            }
        });
        // Only redirect the wallet branch after MagicOS has handled the key gesture.
        XposedHelpers.findAndHookMethod("com.android.server.policy.HwPhoneWindowManagerEx", loader,
                "launchWalletSwipe", Handler.class, long.class, new XC_MethodHook() {
            @Override protected void beforeHookedMethod(MethodHookParam call) {
                if (!Boolean.TRUE.equals(doublePress.get())) return;
                try {
                    Context context = (Context) XposedHelpers.getObjectField(call.thisObject, "mContext");
                    if (!enabledAndPinned(context, loader)) return;
                    Intent intent = new Intent().setComponent(new ComponentName(PACKAGE,
                            PACKAGE + ".ui.quick.DoubleClickActivity"))
                            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
                    Object current = XposedHelpers.getStaticObjectField(android.os.UserHandle.class, "CURRENT");
                    XposedHelpers.callMethod(context, "startActivityAsUser", intent, current);
                    call.setResult(null);
                } catch (Exception unavailable) {
                    XposedBridge.log("[SYHX] Native wallet shortcut retained");
                }
            }
        });
    }

    private static boolean enabledAndPinned(Context context, ClassLoader loader) throws Exception {
        int setting = Settings.Global.getInt(context.getContentResolver(), ENABLED, -1);
        if (setting < 0) {
            Class<?> policy = XposedHelpers.findClass("com.android.server.policy.HwPhoneWindowManager",
                    loader);
            Object wallet = XposedHelpers.callStaticMethod(policy, "getDefaultWalletPackage", context);
            if (!PACKAGE.equals(wallet) && !"com.mipay.wallet".equals(wallet)) return false;
        } else if (setting != 1) return false;
        File source = new File(context.getPackageManager().getApplicationInfo(PACKAGE, 0).sourceDir);
        if (!source.getPath().equals(verifiedPath) || source.lastModified() != verifiedModified
                || source.length() != verifiedLength) {
            verified = PinnedApk.matches(source);
            verifiedPath = source.getPath();
            verifiedModified = source.lastModified();
            verifiedLength = source.length();
        }
        return verified;
    }

}
