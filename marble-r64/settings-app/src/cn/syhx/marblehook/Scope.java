package cn.syhx.marblehook;

import java.io.*;
import java.util.Arrays;

/** Shared by the settings panel and by the read-only module dispatcher. */
public final class Scope {
    public static boolean fixed(String id, String target) {
        return "android".equals(target) || ("wallet-compat".equals(id) && "com.android.se".equals(target));
    }

    public static String key(String id, String target) {
        return "marble_scope_" + id + "_" + target;
    }

    public static boolean sameApk(File installed, File approved) throws IOException {
        if (installed.length() != approved.length()) return false;
        try (InputStream first = new BufferedInputStream(new FileInputStream(installed));
             InputStream second = new BufferedInputStream(new FileInputStream(approved))) {
            byte[] a = new byte[16384], b = new byte[16384];
            int n;
            while ((n = first.readNBytes(a, 0, a.length)) > 0) {
                if (second.readNBytes(b, 0, n) != n || !Arrays.equals(a, b)) return false;
            }
            return second.read() == -1;
        }
    }
}
