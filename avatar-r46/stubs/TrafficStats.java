package android.net;

public class TrafficStats {
    public static long rx, tx;
    public static int reads;
    public static boolean unavailable;
    public static long getUidRxBytes(int uid) {
        if (uid != 10083) throw new AssertionError(uid);
        if (unavailable) throw new IllegalStateException();
        reads++;
        return rx;
    }
    public static long getUidTxBytes(int uid) {
        if (uid != 10083) throw new AssertionError(uid);
        reads++;
        return tx;
    }
}
