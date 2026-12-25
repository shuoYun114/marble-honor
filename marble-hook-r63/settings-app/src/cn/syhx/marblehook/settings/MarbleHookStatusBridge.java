package cn.syhx.marblehook.settings;

/**
 * Self-check bridge for the MarbleHook framework status card.
 *
 * <p>The framework's BuiltinEntry hooks these two static methods so the settings app can
 * report the live hook state. The defaults below are the offline-safe fallback used when
 * the hook is not installed or not active in this process.</p>
 */
public final class MarbleHookStatusBridge {
    private MarbleHookStatusBridge() {
    }

    public static boolean isHookActive() { return false; }

    public static String getActiveSummary() { return ""; }
}
