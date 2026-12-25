package cn.syhx.tsmcompat;

import java.io.File;
import java.io.FileInputStream;
import java.security.MessageDigest;

/** Author: 烁云辉霞. Shared APK identity check with no dependency on the Hook runtime. */
final class PinnedApk {
    private static final String SHA256 = "b54d9c4594a9b586fccbda23d88084f59e5f06e61d44946b604087991c8bb7f2";

    static boolean isolate(String name, Object uid, File apk) throws Exception {
        return "com.miui.tsmclient".equals(name) && "android.uid.nfc".equals(uid) && matches(apk);
    }

    static boolean matches(File apk) throws Exception {
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        try (FileInputStream input = new FileInputStream(apk)) {
            byte[] buffer = new byte[65536];
            int read;
            while ((read = input.read(buffer)) != -1) digest.update(buffer, 0, read);
        }
        StringBuilder hex = new StringBuilder(64);
        for (byte value : digest.digest()) {
            hex.append(Character.forDigit((value >>> 4) & 15, 16));
            hex.append(Character.forDigit(value & 15, 16));
        }
        return SHA256.contentEquals(hex);
    }
}
