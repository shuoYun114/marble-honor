package cn.syhx.marblehook.settings;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.zip.*;

final class ModuleArchive {
    boolean legacy, modern;
    final Set<String> scopes = new LinkedHashSet<>();
    final Set<String> entries = new LinkedHashSet<>();

    void addScope(String value) {
        for (String token : value.split("[,;\\s]+")) {
            if (token.matches("[a-zA-Z_][a-zA-Z0-9_]*(\\.[a-zA-Z_][a-zA-Z0-9_]*)*"))
                scopes.add(token);
        }
    }

    void read(String path) throws IOException {
        try (ZipFile apk = new ZipFile(path)) {
            legacy |= apk.getEntry("assets/xposed_init") != null;
            modern |= apk.getEntry("META-INF/xposed/java_init.list") != null
                    || apk.getEntry("META-INF/xposed/native_init.list") != null;
            ZipEntry entryPoint = apk.getEntry("assets/xposed_init");
            if (entryPoint != null) {
                try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                        apk.getInputStream(entryPoint), StandardCharsets.UTF_8))) {
                    String line;
                    while ((line = reader.readLine()) != null) {
                        String name = line.split("#", 2)[0].trim();
                        if (name.matches("[a-zA-Z_$][a-zA-Z0-9_$.]*")) entries.add(name);
                    }
                }
            }
            ZipEntry entry = apk.getEntry("META-INF/xposed/scope.list");
            if (entry == null) return;
            try (InputStream in = apk.getInputStream(entry)) {
                byte[] data = in.readNBytes(65537);
                if (data.length > 65536) return;
                for (String line : new String(data, StandardCharsets.UTF_8).split("\n"))
                    addScope(line.split("#", 2)[0]);
            }
        }
    }
    static boolean sameApk(File installed, File approved) throws java.io.IOException {
        if (installed.length() != approved.length()) return false;
        try (java.io.BufferedInputStream first = new java.io.BufferedInputStream(new FileInputStream(installed));
             java.io.BufferedInputStream second = new java.io.BufferedInputStream(new FileInputStream(approved))) {
            byte[] a = new byte[16384], b = new byte[16384];
            int n;
            while ((n = first.readNBytes(a, 0, a.length)) > 0) {
                if (second.readNBytes(b, 0, n) != n || !Arrays.equals(a, b)) return false;
            }
            return second.read() == -1;
        }
    }

}
