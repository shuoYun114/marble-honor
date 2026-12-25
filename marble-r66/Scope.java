package cn.syhx.marblehook;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.*;
import java.util.*;

/** Shared by the settings panel, system_server registry sync, and module dispatcher. */
public final class Scope {
    public static final String USER_MODULES_KEY = "marble_hook_user_modules";
    public static final String USER_SCOPES_DIR = "/data/system/marblehook";
    public static final String USER_SCOPES_FILE = USER_SCOPES_DIR + "/scopes.json";

    public static final class UserModuleConfig {
        public boolean enabled;
        public final Set<String> scopes = new LinkedHashSet<>();

        public UserModuleConfig() {
        }

        public UserModuleConfig(boolean enabled, Collection<String> scopes) {
            this.enabled = enabled;
            if (scopes != null) {
                for (String s : scopes) {
                    if (isValidPackageName(s)) this.scopes.add(s);
                }
            }
        }
    }

    public static boolean fixed(String id, String target) {
        return "android".equals(target) || ("wallet-compat".equals(id) && "com.android.se".equals(target));
    }

    public static String key(String id, String target) {
        return "marble_scope_" + id + "_" + target;
    }

    public static boolean isValidPackageName(String pkg) {
        if (pkg == null || pkg.isEmpty() || pkg.length() > 160) return false;
        if ("android".equals(pkg)) return true;
        return pkg.matches("[a-zA-Z_][a-zA-Z0-9_]*(\\.[a-zA-Z_][a-zA-Z0-9_]*)+");
    }

    public static boolean isAllowedModulePath(String path) {
        if (path == null || path.isEmpty() || path.contains("..") || path.indexOf('\0') >= 0) {
            return false;
        }
        return path.startsWith("/data/app/")
                || path.startsWith("/system/")
                || path.startsWith("/system_ext/")
                || path.startsWith("/product/")
                || path.startsWith("/vendor/");
    }

    public static Map<String, UserModuleConfig> parseUserConfig(String raw) {
        Map<String, UserModuleConfig> out = new LinkedHashMap<>();
        if (raw == null || raw.trim().isEmpty()) return out;
        try {
            JSONObject root = new JSONObject(raw);
            Iterator<String> keys = root.keys();
            while (keys.hasNext()) {
                String modPkg = keys.next();
                if (!isValidPackageName(modPkg) || "android".equals(modPkg)) continue;
                JSONObject obj = root.optJSONObject(modPkg);
                if (obj == null) continue;
                UserModuleConfig cfg = new UserModuleConfig();
                cfg.enabled = obj.optBoolean("enabled", false);
                JSONArray arr = obj.optJSONArray("scopes");
                if (arr != null) {
                    for (int i = 0; i < arr.length(); i++) {
                        String target = arr.optString(i, "").trim();
                        if (isValidPackageName(target)) {
                            cfg.scopes.add(target);
                        }
                    }
                }
                out.put(modPkg, cfg);
            }
        } catch (JSONException ignored) {
            return out;
        }
        return out;
    }

    public static String encodeUserConfig(Map<String, UserModuleConfig> map) {
        JSONObject root = new JSONObject();
        if (map != null) {
            for (Map.Entry<String, UserModuleConfig> entry : map.entrySet()) {
                String modPkg = entry.getKey();
                UserModuleConfig cfg = entry.getValue();
                if (!isValidPackageName(modPkg) || "android".equals(modPkg) || cfg == null) continue;
                if (!cfg.enabled && cfg.scopes.isEmpty()) continue;
                try {
                    JSONObject obj = new JSONObject();
                    obj.put("enabled", cfg.enabled);
                    JSONArray scopes = new JSONArray();
                    for (String target : cfg.scopes) {
                        if (isValidPackageName(target)) scopes.put(target);
                    }
                    obj.put("scopes", scopes);
                    root.put(modPkg, obj);
                } catch (JSONException ignored) {
                }
            }
        }
        return root.toString();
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
