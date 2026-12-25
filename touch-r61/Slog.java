package android.util;

// 只用于宿主机编译与回放。
public class Slog {
    public static final java.util.List<String> messages = new java.util.concurrent.CopyOnWriteArrayList<>();
    public static int i(String tag, String message) { messages.add(message); return 0; }
    public static int w(String tag, String message) { messages.add(message); return 0; }
    public static int w(String tag, String message, Throwable failure) { return w(tag, message); }
}
