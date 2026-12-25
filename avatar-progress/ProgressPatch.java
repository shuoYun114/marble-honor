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

// 沿用 r47 的任务入口和窗口字段，只补两个上报快照并替换私有判定。
class ProgressPatch extends WindowPatch {
    static ClassDef update(ClassDef cls, Iterable<? extends Field> fields, Iterable<? extends Method> methods) {
        return new ImmutableClassDef(cls.getType(), cls.getAccessFlags(), cls.getSuperclass(), cls.getInterfaces(),
                cls.getSourceFile(), cls.getAnnotations(), fields, methods);
    }

    static ClassDef addSnapshots(ClassDef callback, ClassDef patch) {
        var snapshots = new HashMap<String, Field>();
        for (var f : patch.getInstanceFields()) {
            if (!f.getType().equals("J") || f.getAccessFlags() != 0) throw new AssertionError(f);
            snapshots.put(f.getName(), f);
        }
        var fields = new ArrayList<Field>();
        for (var f : callback.getFields()) {
            if (FIELDS.contains(f.getName())) {
                if (!f.equals(snapshots.remove(f.getName())) || f.getAccessFlags() != 0) throw new AssertionError(f);
            } else if (snapshots.containsKey(f.getName())) throw new AssertionError(f);
            fields.add(f);
        }
        if (!snapshots.keySet().equals(Set.of("marbleDownload", "marbleUpload")))
            throw new AssertionError(snapshots.keySet());
        fields.addAll(snapshots.values());
        return update(callback, fields, callback.getMethods());
    }

    public static void main(String[] args) throws Exception {
        var expected = read(args[0]);
        var patch = read(args[1]);
        var owner = expected.get(OWNER);
        var old = helper(owner);
        var replacement = helper(patch.get(OWNER));
        var methods = new ArrayList<Method>();
        for (var m : owner.getMethods()) methods.add(m.equals(old) ? replacement : m);
        expected.put(OWNER, update(owner, owner.getFields(), methods));
        expected.put(CALLBACK, addSnapshots(expected.get(CALLBACK), patch.get(CALLBACK)));

        var pool = new DexPool(Opcodes.forDexVersion(39));
        for (var cls : expected.values()) pool.internClass(cls);
        var out = new FileDataStore(new File(args[2]));
        try { pool.writeTo(out); } finally { out.close(); }
        var actual = read(args[2]);
        if (!actual.keySet().equals(expected.keySet())) throw new AssertionError("类列表变化");
        for (var cls : expected.values()) {
            if (!CheckTouch.render(cls).equals(CheckTouch.render(actual.get(cls.getType()))))
                throw new AssertionError(cls.getType());
        }
        System.out.println("头像任务进度补丁已回读核对 " + actual.size() + " 个类");
    }
}
