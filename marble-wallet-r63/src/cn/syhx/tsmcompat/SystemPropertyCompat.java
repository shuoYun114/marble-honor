package cn.syhx.tsmcompat;

import java.util.concurrent.ConcurrentHashMap;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedBridge;
import de.robv.android.xposed.XposedHelpers;

/** Keep unsupported MIUI UI preferences local to the TSM process. */
final class SystemPropertyCompat {
    static void install(ClassLoader loader) {
        Class<?> props = XposedHelpers.findClassIfExists("miuix.core.util.SystemProperties", loader);
        if (props == null) return;
        ConcurrentHashMap<String, String> values = new ConcurrentHashMap<>();
        XposedHelpers.findAndHookMethod(props, "set", String.class, String.class, new XC_MethodHook() {
            @Override protected void afterHookedMethod(MethodHookParam call) {
                String key = (String) call.args[0];
                if (!"persist.nfc_cfg.selectcard".equals(key)
                        && !"persist.nfc_cfg.filterenable".equals(key)) return;
                Throwable error = call.getThrowable();
                if (error == null) {
                    values.remove(key);
                } else if (error instanceof SecurityException || (error instanceof RuntimeException
                        && String.valueOf(error.getMessage()).contains("failed to set system property"))) {
                    values.put(key, (String) call.args[1]);
                    call.setResult(null);
                    XposedBridge.log("[SYHX-SysProp] process-local " + key);
                }
            }
        });
        XC_MethodHook read = new XC_MethodHook() {
            @Override protected void afterHookedMethod(MethodHookParam call) {
                String cached = values.get(call.args[0]);
                if (cached == null) return;
                switch (call.method.getName()) {
                    case "get": call.setResult(cached); break;
                    case "getBoolean": call.setResult(Boolean.valueOf(cached)); break;
                    case "getInt":
                        if ("0".equals(cached) || "1".equals(cached)) call.setResult(Integer.valueOf(cached));
                }
            }
        };
        XposedBridge.hookAllMethods(props, "get", read);
        XposedBridge.hookAllMethods(props, "getInt", read);
        XposedBridge.hookAllMethods(props, "getBoolean", read);
    }
}
