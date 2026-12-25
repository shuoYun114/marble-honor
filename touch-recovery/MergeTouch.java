import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import java.io.File;
import java.util.HashMap;
import java.util.Set;

// TouchPatch 只替换原入口。这里添加唯一的重试类，并逐类复查写回结果。
class MergeTouch {
    static final String HELPER = "Lcom/android/server/policy/MarbleTouch;";
    static final Opcodes OPS = Opcodes.forDexVersion(39);

    static HashMap<String, ClassDef> read(String file) throws Exception {
        var result = new HashMap<String, ClassDef>();
        for (var cls : DexFileFactory.loadDexFile(file, OPS).getClasses()) {
            if (result.put(cls.getType(), cls) != null) throw new AssertionError(cls.getType());
        }
        return result;
    }

    public static void main(String[] args) throws Exception {
        var helper = read(args[2]);
        if (!helper.keySet().equals(Set.of(HELPER))) throw new AssertionError(helper.keySet());
        var bridge = read(args[1]);
        if (bridge.containsKey(HELPER)) throw new AssertionError("已有重试类");
        var pool = new DexPool(OPS);
        for (var cls : bridge.values()) pool.internClass(cls);
        pool.internClass(helper.get(HELPER));
        var store = new FileDataStore(new File(args[3]));
        try { pool.writeTo(store); } finally { store.close(); }
        var result = read(args[3]);
        // 合入原框架后两个字符串的索引超过 65535，仅规范化加载指令的宽度。
        var actual = CheckTouch.render(result.remove(HELPER)).replace("\n    const-string/jumbo ", "\n    const-string ");
        if (!CheckTouch.render(helper.get(HELPER)).equals(actual))
            throw new AssertionError(HELPER);
        var original = read(args[0]);
        if (!original.keySet().equals(result.keySet())) throw new AssertionError("类列表变化");
        for (var cls : original.values()) {
            if (!CheckTouch.render(cls).equals(CheckTouch.render(result.get(cls.getType()))))
                throw new AssertionError(cls.getType());
        }
        System.out.println("已核对原有 " + result.size() + " 个类及重试类");
    }
}
