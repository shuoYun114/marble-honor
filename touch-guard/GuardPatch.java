import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.immutable.*;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import java.io.File;
import java.util.*;

// 只换已有的 run() 实现，保留其余手势入口和完整类元数据。
class GuardPatch {
    static String render(ClassDef c) throws Exception {
        return CheckTouch.render(c).replace("\n    const-string/jumbo ", "\n    const-string ");
    }
    public static void main(String[] args) throws Exception {
        var old = MergeTouch.read(args[0]);
        var patch = MergeTouch.read(args[1]);
        String name = MergeTouch.HELPER;
        if (!patch.keySet().equals(Set.of(name)) || old.size()!=5747) throw new AssertionError();
        var helper = patch.get(name);
        var target = old.get(name);
        var methods = new ArrayList<Method>();
        int replaced = 0;
        for (var m : target.getMethods()) {
            if (m.getName().equals("run")) {
                for (var candidate : helper.getMethods()) {
                    if (!candidate.equals(m)) continue;
                    replaced++;
                    m = new ImmutableMethod(name, m.getName(), m.getParameters(), m.getReturnType(),
                        m.getAccessFlags(), m.getAnnotations(), m.getHiddenApiRestrictions(), candidate.getImplementation());
                }
            }
            methods.add(m);
        }
        var updated = new ImmutableClassDef(name, target.getAccessFlags(), target.getSuperclass(), target.getInterfaces(),
            target.getSourceFile(), target.getAnnotations(), target.getFields(), methods);
        if (replaced != 1 || !render(updated).equals(render(helper))) throw new AssertionError(name);
        old.put(name, updated);
        var pool = new DexPool(MergeTouch.OPS);
        for (var cls : old.values()) pool.internClass(cls);
        var store = new FileDataStore(new File(args[2]));
        try { pool.writeTo(store); } finally { store.close(); }
        var after = MergeTouch.read(args[2]);
        if (!old.keySet().equals(after.keySet())) throw new AssertionError();
        for (var key : old.keySet()) {
            if (!render(old.get(key)).equals(render(after.get(key)))) throw new AssertionError(key);
        }
        System.out.println("双击设置重试回读核对 " + old.size() + " 个类");
    }
}
