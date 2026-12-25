package android.os;

public class PowerManager {
    public static final int PARTIAL_WAKE_LOCK = 1;
    public static volatile boolean interactive;
    public static volatile int held;
    public boolean isInteractive() { return interactive; }
    public WakeLock newWakeLock(int level, String tag) {
        assert level == PARTIAL_WAKE_LOCK;
        return new WakeLock();
    }
    public static class WakeLock {
        public void acquire(long timeout) { assert timeout == 1000 && held == 0; held++; }
        public void release() { assert held == 1; held--; }
    }
}
