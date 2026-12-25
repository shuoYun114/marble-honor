package cn.syhx.tsmcompat;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.os.Handler;
import android.provider.Settings;
import android.view.KeyEvent;
import java.io.File;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedBridge;
import de.robv.android.xposed.XposedHelpers;

/** Author: 烁云辉霞. Maps the power double-click shortcut cleanly; retains native lock & key handling. */
final class PowerShortcutCompat {
    private static final String PACKAGE = "com.miui.tsmclient";
    private static final String ENABLED = "syhx_tsm_power_shortcut";
    private static final ThreadLocal<Boolean> doublePress = new ThreadLocal<>();
    private static volatile long lastLaunchTime = -10_000L;
    private static String verifiedPath;
    private static long verifiedModified;
    private static long verifiedLength;
    private static boolean verified;

    static void install(final ClassLoader loader) {
        // Ensure SingleKeyGestureDetector recognizes double-press even if MagicOS power_double_click is 0.
        try {
            XposedHelpers.findAndHookMethod("com.android.server.policy.PhoneWindowManager", loader,
                    "getMaxMultiPressPowerCount", new XC_MethodHook() {
                @Override protected void afterHookedMethod(MethodHookParam call) {
                    try {
                        Object res = call.getResult();
                        if (!(res instanceof Integer) || (Integer) res >= 2) return;
                        Context context = (Context) XposedHelpers.getObjectField(call.thisObject, "mContext");
                        if (context != null && explicitlyEnabledAndPinned(context)) {
                            call.setResult(2);
                        }
                    } catch (Throwable ignored) {
                    }
                }
            });
        } catch (Throwable unavailable) {
            XposedBridge.log("[SYHX] getMaxMultiPressPowerCount hook skipped: " + unavailable);
        }

        XposedHelpers.findAndHookMethod("com.android.server.policy.PhoneWindowManager", loader,
                "powerPress", long.class, int.class, int.class, boolean.class, new XC_MethodHook() {
            @Override protected void beforeHookedMethod(MethodHookParam call) {
                int count = (Integer) call.args[1];
                doublePress.set(count == 2);
                if (count != 2) return;
                try {
                    Context context = (Context) XposedHelpers.getObjectField(call.thisObject, "mContext");
                    if (context == null || !explicitlyEnabledAndPinned(context)) return;
                    if (hasPowerPolicyBlock(call.thisObject) || isUnderwaterCamera(call.thisObject)) return;
                    long eventTime = (Long) call.args[0];
                    if (eventTime >= lastLaunchTime && eventTime - lastLaunchTime < 1000L) {
                        call.setResult(null);
                        return;
                    }
                    int displayId = (Integer) call.args[2];
                    wakeIfNeeded(call.thisObject, displayId, eventTime);
                    launchDoubleClickActivity(context);
                    lastLaunchTime = eventTime;
                    call.setResult(null);
                } catch (Throwable unavailable) {
                    XposedBridge.log("[SYHX] Direct power shortcut fallback: " + unavailable);
                }
            }
            @Override protected void afterHookedMethod(MethodHookParam call) {
                doublePress.remove();
            }
        });

        // Also keep native wallet-branch redirection when syhx_tsm_power_shortcut is unset (-1).
        XposedHelpers.findAndHookMethod("com.android.server.policy.HwPhoneWindowManagerEx", loader,
                "launchWalletSwipe", Handler.class, long.class, new XC_MethodHook() {
            @Override protected void beforeHookedMethod(MethodHookParam call) {
                if (!Boolean.TRUE.equals(doublePress.get())) return;
                try {
                    Context context = (Context) XposedHelpers.getObjectField(call.thisObject, "mContext");
                    if (!enabledAndPinned(context, loader)) return;
                    launchDoubleClickActivity(context);
                    call.setResult(null);
                } catch (Exception unavailable) {
                    XposedBridge.log("[SYHX] Native wallet shortcut retained");
                }
            }
        });
    }

    private static boolean hasPowerPolicyBlock(Object pwm) {
        try {
            Object blocked = XposedHelpers.callMethod(pwm, "hasPowerKeyPolicy", 4);
            return Boolean.TRUE.equals(blocked);
        } catch (Throwable ignored) {
            return false;
        }
    }

    private static boolean isUnderwaterCamera(Object pwm) {
        try {
            Object ex = XposedHelpers.getObjectField(pwm, "mHwPWMEx");
            if (ex == null) return false;
            return Boolean.TRUE.equals(XposedHelpers.callMethod(ex, "isUnderwaterCameraMode"));
        } catch (Throwable ignored) {
            return false;
        }
    }

    private static void wakeIfNeeded(Object pwm, int displayId, long eventTime) {
        try {
            Object policy = XposedHelpers.getObjectField(pwm, "mDefaultDisplayPolicy");
            if (policy != null && Boolean.FALSE.equals(XposedHelpers.callMethod(policy, "isAwake"))) {
                XposedHelpers.callMethod(pwm, "wakeUpFromWakeKey", displayId, eventTime,
                        KeyEvent.KEYCODE_POWER, false, 0);
            }
        } catch (Throwable ignored) {
        }
    }

    private static void launchDoubleClickActivity(Context context) {
        Intent intent = new Intent().setComponent(new ComponentName(PACKAGE,
                PACKAGE + ".ui.quick.DoubleClickActivity"))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        Object current = XposedHelpers.getStaticObjectField(android.os.UserHandle.class, "CURRENT");
        XposedHelpers.callMethod(context, "startActivityAsUser", intent, current);
    }

    static boolean explicitlyEnabledAndPinned(Context context) throws Exception {
        int setting = Settings.Global.getInt(context.getContentResolver(), ENABLED, -1);
        if (setting != 1) return false;
        return verifyPinnedTsm(context);
    }

    private static boolean enabledAndPinned(Context context, ClassLoader loader) throws Exception {
        int setting = Settings.Global.getInt(context.getContentResolver(), ENABLED, -1);
        if (setting < 0) {
            Class<?> policy = XposedHelpers.findClass("com.android.server.policy.HwPhoneWindowManager",
                    loader);
            Object wallet = XposedHelpers.callStaticMethod(policy, "getDefaultWalletPackage", context);
            if (!PACKAGE.equals(wallet) && !"com.mipay.wallet".equals(wallet)) return false;
        } else if (setting != 1) return false;
        return verifyPinnedTsm(context);
    }

    private static boolean verifyPinnedTsm(Context context) throws Exception {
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
