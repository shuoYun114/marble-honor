package android.os;
import java.util.concurrent.CopyOnWriteArrayList;
public class Handler {
    public static final CopyOnWriteArrayList<Runnable> queue = new CopyOnWriteArrayList<>();
    public static boolean stopped;
    public Handler(Looper main) {}
    public boolean postDelayed(Runnable r, long ms) {
        if (ms != 300000L) throw new AssertionError();
        return !stopped && queue.add(r);
    }
    public boolean post(Runnable r) { if (stopped) return false; r.run(); return true; }
    public void removeCallbacks(Runnable r) { queue.removeIf(x -> x == r); }
}
