package android.os;
public class Handler {
    private final Looper looper;
    public Handler(Looper looper) { this.looper = looper; }
    public Looper getLooper() { return looper; }
    public static Runnable expiry;
    public boolean postDelayed(Runnable job, long delay) { expiry = job; return true; }
}
