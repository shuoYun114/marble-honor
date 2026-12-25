package android.content;

import java.util.Map;
import java.util.Set;

// 仅供编译与 JVM 回归使用的 SharedPreferences 最小桩，绝不进入框架 DEX。
public interface SharedPreferences {
    interface Editor {
        Editor putString(String key, String value);
        Editor remove(String key);
        Editor clear();
        boolean commit();
        void apply();
    }
    String getString(String key, String defValue);
    Map<String, ?> getAll();
    Set<String> getStringSet(String key, Set<String> defValues);
    Editor edit();
}
