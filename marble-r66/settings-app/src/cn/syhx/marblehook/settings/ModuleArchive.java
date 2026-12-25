package cn.syhx.marblehook.settings;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.zip.*;

final class ModuleArchive {
    String source;
    String[] splits;
    boolean legacy, modern;
    final Set<String> scopes = new LinkedHashSet<>();
    final Set<String> entries = new LinkedHashSet<>();

    void addScope(String value) {
        for (String token : value.split("[,;\\s]+")) {
            if ("android".equals(token) || "system_framework".equals(token)) {
                scopes.add("android");
            } else if (token.matches("[a-zA-Z_][a-zA-Z0-9_]*(\\.[a-zA-Z_][a-zA-Z0-9_]*)+")) {
                scopes.add(token);
            }
        }
    }

    private void readEntryList(ZipFile apk, String name) throws IOException {
        ZipEntry entryPoint = apk.getEntry(name);
        if (entryPoint == null) return;
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                apk.getInputStream(entryPoint), StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) {
                String cls = line.split("#", 2)[0].trim();
                if (cls.matches("[a-zA-Z_$][a-zA-Z0-9_$.]*")) entries.add(cls);
            }
        }
    }

    void read(String path) throws IOException {
        try (ZipFile apk = new ZipFile(path)) {
            legacy |= apk.getEntry("assets/xposed_init") != null;
            modern |= apk.getEntry("META-INF/xposed/java_init.list") != null
                    || apk.getEntry("META-INF/xposed/native_init.list") != null;
            readEntryList(apk, "assets/xposed_init");
            readEntryList(apk, "META-INF/xposed/java_init.list");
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
}
