package android.os;
public class HwBinder {
    public static int calls;
    public static IHwBinder service;
    public static boolean unavailable;
    public static IHwBinder getService(String hal, String name, boolean wait) throws Exception {
        if (!hal.equals("vendor.xiaomi.hw.touchfeature" + "@1.0::ITouchFeature") || !name.equals("default") || wait)
            throw new AssertionError();
        calls++;
        if (unavailable) throw new Exception();
        return service;
    }
}
