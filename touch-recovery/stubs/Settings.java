package android.provider;
import android.content.ContentResolver;
public class Settings {
    public static class Secure {
        public static int setting;
        public static Runnable beforeRead;
        public static int getIntForUser(ContentResolver resolver, String name, int fallback, int user) {
            if (resolver == null || !name.equals("wakeup_double_switch_state") || fallback != -1
                    || user != android.app.ActivityManager.current) throw new AssertionError();
            if (beforeRead != null) beforeRead.run();
            return setting;
        }
    }
}
