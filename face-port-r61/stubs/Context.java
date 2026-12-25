package android.content;

import java.util.HashMap;
import java.util.Map;
import java.util.Set;

public class Context {
    public static boolean failCommit;
    public static final java.util.concurrent.atomic.AtomicInteger writers = new java.util.concurrent.atomic.AtomicInteger();
    public static volatile boolean overlap;
    public static final int MODE_PRIVATE = 0;
    public static final Map<String, Map<String, String>> PREFS = new HashMap<>();

    public Context getApplicationContext() { return this; }
    public String getOpPackageName() { return android.app.ActivityThread.pkg; }
    public android.os.Handler getMainThreadHandler() { throw new AssertionError("主线程收到了挑战"); }
    public SharedPreferences getSharedPreferences(String name, int mode) {
        assert mode == MODE_PRIVATE;
        String bucket = getOpPackageName() + ":" + name;
        Map<String, String> store = PREFS.computeIfAbsent(bucket, k -> new HashMap<>());
        return new SharedPreferences() {
            @Override public String getString(String key, String defValue) {
                return store.getOrDefault(key, defValue);
            }
            @Override public Map<String, ?> getAll() { return new HashMap<>(store); }
            @Override public Set<String> getStringSet(String key, Set<String> defValues) { return defValues; }
            @Override public Editor edit() {
                Map<String, String> pending = new HashMap<>(store);
                return new Editor() {
                    @Override public Editor putString(String key, String value) {
                        if (value == null) pending.remove(key);
                        else pending.put(key, value);
                        return this;
                    }
                    @Override public Editor remove(String key) { pending.remove(key); return this; }
                    @Override public Editor clear() { pending.clear(); return this; }
                    @Override public boolean commit() {
                        if (writers.incrementAndGet() != 1) overlap = true;
                        try {
                            if (failCommit) return false;
                            Thread.yield();
                            store.clear(); store.putAll(pending); return true;
                        } finally { writers.decrementAndGet(); }
                    }
                    @Override public void apply() { commit(); }
                };
            }
        };
    }
    public <T> T getSystemService(Class<T> type) {
        try { return type.getConstructor().newInstance(); }
        catch (Exception e) { throw new AssertionError(e); }
    }
}
