package android.os;
import java.util.ArrayList;
public class Handler {
    public final ArrayList<Runnable> queue = new ArrayList<>();
    public final ArrayList<Long> delays = new ArrayList<>();
    public boolean active = true;
    public boolean postDelayed(Runnable task, long delay) {
        if (!active) return false;
        queue.add(task);
        delays.add(delay);
        return true;
    }
    public void removeCallbacks(Runnable task) { queue.remove(task); }
    public void next() { queue.remove(0).run(); }
}
