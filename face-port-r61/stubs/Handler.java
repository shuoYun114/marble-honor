package android.os;
import java.util.ArrayDeque;
public class Handler {
    private final Looper looper;
    public Handler(Looper looper) { this.looper = looper; }
    public Looper getLooper() { return looper; }
    public static Runnable expiry, timeout;
    private static final ArrayDeque<Runnable> jobs = new ArrayDeque<>();
    public boolean post(Runnable job) { return jobs.add(job); }
    public static void drain() { while (!jobs.isEmpty()) jobs.remove().run(); }
    public boolean postDelayed(Runnable job, long delay) {
        assert delay > 0;
        if (delay == 120000) expiry = job;
        else timeout = job;
        return true;
    }
    public void removeCallbacks(Runnable job) {
        if (timeout == job) timeout = null;
        if (expiry == job) expiry = null;
        jobs.remove(job);
    }
}
