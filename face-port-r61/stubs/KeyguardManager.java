package android.app;
public class KeyguardManager {
    public static boolean locked, secure = true;
    public boolean isDeviceSecure() { return secure; }
    public boolean isDeviceLocked() { return locked; }
    public boolean isKeyguardLocked() { return locked; }
}
