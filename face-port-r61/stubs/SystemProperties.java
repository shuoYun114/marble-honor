package android.os;
public class SystemProperties {
    public static boolean weak, denied;
    public static boolean getBoolean(String name, boolean fallback) {
        assert name.equals("ro.config.weakauth_face_limit") && !fallback;
        if (denied) throw new SecurityException();
        return weak;
    }
}
