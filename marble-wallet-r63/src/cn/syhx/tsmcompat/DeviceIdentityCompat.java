package cn.syhx.tsmcompat;

import android.content.Context;
import android.telephony.TelephonyManager;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedBridge;
import de.robv.android.xposed.XposedHelpers;

/** Author: 烁云辉霞. Uses a permission-checked real device ID only when the host lacks the MIUI VAID API. */
final class DeviceIdentityCompat {
    static void install(ClassLoader loader) {
        try {
            Class<?> provider = XposedHelpers.findClassIfExists("com.android.id.impl.IdProviderImpl", null);
            if (provider != null) try { provider.getMethod("getVAID", Context.class); return; }
            catch (NoSuchMethodException unavailableOnHost) { /* No VAID on this host. */ }
            XposedHelpers.findAndHookMethod("com.miui.tsmclient.mitsmsdk.DeviceInfoImpl", loader,
                    "getDeviceId", Context.class, new XC_MethodHook() {
                        private boolean reported;
                        @Override protected void afterHookedMethod(MethodHookParam call) {
                            if (call.hasThrowable() || (call.getResult() instanceof String
                                    && !((String) call.getResult()).isEmpty())) return;
                            try {
                                Context context = (Context) call.args[0];
                                TelephonyManager telephone = context.getSystemService(TelephonyManager.class);
                                String identifier = telephone == null ? null : telephone.getImei(0);
                                if (identifier != null && !identifier.isEmpty()) call.setResult(identifier);
                                if (!reported) {
                                    reported = true;
                                    XposedBridge.log("[SYHX-DeviceIdentity] Permission-checked hardware ID present="
                                            + (identifier != null && !identifier.isEmpty()));
                                }
                            } catch (Throwable deniedOrUnavailable) {
                                if (!reported) {
                                    reported = true;
                                    XposedBridge.log("[SYHX-DeviceIdentity] Hardware ID unavailable: "
                                            + deniedOrUnavailable.getClass().getName());
                                }
                            }
                        }
                    });
        } catch (Throwable failure) {
            XposedBridge.log("[SYHX-DeviceIdentity] Adapter unavailable: " + failure.getClass().getName());
        }
    }
}
