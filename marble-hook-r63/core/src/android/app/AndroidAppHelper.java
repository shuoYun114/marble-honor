package android.app;

import android.content.pm.ApplicationInfo;

import java.lang.reflect.Method;

/**
 * Minimal compatibility shim for Xposed API 82 {@code android.app.AndroidAppHelper}.
 * All lookups go through reflection against {@code android.app.ActivityThread}
 * and degrade gracefully when the host does not expose the hidden API.
 */
public final class AndroidAppHelper {
    private static final String ACTIVITY_THREAD = "android.app.ActivityThread";
    private static final String FALLBACK_PACKAGE = "android";

    private AndroidAppHelper() {
    }

    private static Object invokeStatic(String methodName) {
        try {
            Class<?> activityThread = Class.forName(ACTIVITY_THREAD);
            Method method = activityThread.getDeclaredMethod(methodName);
            method.setAccessible(true);
            return method.invoke(null);
        } catch (Throwable t) {
            return null;
        }
    }

    /**
     * Returns the current process's Application instance, or {@code null} if unavailable.
     */
    public static Application currentApplication() {
        Application app = cn.syhx.marblehook.core.MarbleHookRuntime.currentApplication();
        if (app != null) return app;
        Object value = invokeStatic("currentApplication");
        return value instanceof Application ? (Application) value : null;
    }

    /**
     * Returns the current process's package name, defaulting to {@code "android"}.
     */
    public static String currentPackageName() {
        Object value = invokeStatic("currentPackageName");
        return value instanceof String ? (String) value : FALLBACK_PACKAGE;
    }

    /**
     * Returns the current process name, defaulting to {@code "android"}.
     */
    public static String currentProcessName() {
        Object value = invokeStatic("currentProcessName");
        return value instanceof String ? (String) value : FALLBACK_PACKAGE;
    }

    /**
     * Returns the current Application's {@link ApplicationInfo}, or {@code null}.
     */
    public static ApplicationInfo currentApplicationInfo() {
        try {
            Application app = currentApplication();
            if (app == null) {
                return null;
            }
            return app.getApplicationInfo();
        } catch (Throwable t) {
            return null;
        }
    }
}
