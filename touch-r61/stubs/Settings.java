package android.provider;

import android.content.ContentResolver;

public class Settings {
    public static class Secure {
        public static volatile int setting;
        public static Runnable beforeRead;
        public static int power = -1, owner = -1, writes;
        public static boolean reject;
        public static int getIntForUser(ContentResolver resolver, String name, int fallback, int user) {
            if (resolver == null || !name.equals("wakeup_double_switch_state") || fallback != -1
                    || user != android.app.ActivityManager.current) throw new AssertionError();
            if (beforeRead != null) beforeRead.run();
            return setting;
        }
        public static boolean putIntForUser(ContentResolver resolver, String name, int value, int user) {
            if (resolver == null || !name.equals("double_tap_to_wake") || user < 0
                    || user != android.app.ActivityManager.current || (value != 0 && value != 1))
                throw new AssertionError();
            writes++;
            if (reject) return false;
            owner = user;
            power = value;
            return true;
        }
    }
}
