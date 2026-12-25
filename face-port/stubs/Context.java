package android.content;
public class Context {
    public Context getApplicationContext() { return this; }
    public String getOpPackageName() { return android.app.ActivityThread.pkg; }
    public android.os.Handler getMainThreadHandler() { throw new AssertionError("主线程收到了挑战"); }
    public <T> T getSystemService(Class<T> type) {
        try { return type.getConstructor().newInstance(); }
        catch (Exception e) { throw new AssertionError(e); }
    }
}
