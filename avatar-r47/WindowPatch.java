import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.iface.Field;
import com.android.tools.smali.dexlib2.iface.Method;
import com.android.tools.smali.dexlib2.immutable.ImmutableClassDef;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import java.io.File;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.Set;

// 在原有续跑入口上替换一个私有方法；JobCallback 每次执行重新创建。
class WindowPatch {
    static final String OWNER = "Lcom/android/server/job/JobServiceContext;";
    static final String CALLBACK = "Lcom/android/server/job/JobServiceContext$JobCallback;";
    static final String METHOD = OWNER + "->marbleAvatarStopReason(Ljava/lang/String;)Ljava/lang/String;";
    static final Set<String> FIELDS = Set.of("marbleSince", "marbleRx", "marbleTx");

    static Method helper(ClassDef cls) {
        for (var m : cls.getDirectMethods()) {
            if (METHOD.equals(m.toString()) && m.getAccessFlags() == 2 && m.getImplementation() != null) return m;
        }
        throw new IllegalStateException("未找到 r46 私有方法");
    }

    static ClassDef edit(ClassDef cls, Method replacement, HashMap<String, Field> window, boolean undo) {
        if (!cls.getType().equals(OWNER) && !cls.getType().equals(CALLBACK)) return cls;
        var methods = new ArrayList<Method>();
        for (var m : cls.getMethods()) methods.add(METHOD.equals(m.toString()) ? replacement : m);
        var fields = new ArrayList<Field>();
        int removed = 0;
        for (var f : cls.getFields()) {
            if (cls.getType().equals(CALLBACK) && FIELDS.contains(f.getName())) {
                if (!f.equals(window.get(f.getName())) || f.getAccessFlags() != 0) throw new AssertionError(f);
                removed++;
            } else fields.add(f);
        }
        if (cls.getType().equals(CALLBACK)) {
            if (removed != (undo ? 3 : 0)) throw new AssertionError(removed);
            if (!undo) fields.addAll(window.values());
        }
        return new ImmutableClassDef(cls.getType(), cls.getAccessFlags(), cls.getSuperclass(), cls.getInterfaces(),
            cls.getSourceFile(), cls.getAnnotations(), fields, methods);
    }

    static HashMap<String, ClassDef> read(String path) throws Exception {
        var map = new HashMap<String, ClassDef>();
        for (var cls : DexFileFactory.loadDexFile(path, Opcodes.forDexVersion(39)).getClasses())
            map.put(cls.getType(), cls);
        if (!map.containsKey(OWNER) || !map.containsKey(CALLBACK)) throw new AssertionError("缺少任务类");
        return map;
    }

    public static void main(String[] args) throws Exception {
        var patch = read(args[1]);
        var window = new HashMap<String, Field>();
        for (var f : patch.get(CALLBACK).getInstanceFields()) {
            if (!f.getType().equals("J") || f.getAccessFlags() != 0) throw new AssertionError(f);
            window.put(f.getName(), f);
        }
        if (!window.keySet().equals(FIELDS)) throw new AssertionError(window.keySet());
        var source = read(args[0]);
        var old = helper(source.get(OWNER));
        var replacement = helper(patch.get(OWNER));
        var pool = new DexPool(Opcodes.forDexVersion(39));
        for (var cls : source.values()) pool.internClass(edit(cls, replacement, window, false));
        var out = new FileDataStore(new File(args[2]));
        try { pool.writeTo(out); } finally { out.close(); }
        var result = read(args[2]);
        if (!source.keySet().equals(result.keySet())) throw new AssertionError("类列表变化");
        for (var cls : source.values()) {
            var restored = edit(result.get(cls.getType()), old, window, true);
            if (!CheckTouch.render(cls).equals(CheckTouch.render(restored))) throw new AssertionError(cls.getType());
        }
        System.out.println("头像任务窗口已回读 " + source.size() + " 个类");
    }
}
