import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.analysis.ClassPath;
import com.android.tools.smali.dexlib2.analysis.DexClassProvider;
import com.android.tools.smali.dexlib2.analysis.MethodAnalyzer;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import java.io.File;
import java.util.Set;

// 先用同一工具链复编旧类，与 r58 对照。只替换下发类并加入事件线程，保留调用方及权限校验。
class TouchR61Patch {
    public static void main(String[] args) throws Exception {
        var expected = MergeTouch.read(args[0]);
        var baseline = MergeTouch.read(args[1]);
        var candidate = MergeTouch.read(args[2]);
        String type = MergeTouch.HELPER;
        String listener = "Lcom/android/server/policy/MarbleTap;";
        if (expected.containsKey(listener) || expected.size() != 5748 || !baseline.keySet().equals(Set.of(type)) ||
            !candidate.keySet().equals(Set.of(type, listener)) ||
            !SerialPatch.render(expected.get(type)).equals(SerialPatch.render(baseline.get(type))))
            throw new AssertionError("双击基线与复编结果不符");
        expected.putAll(candidate);
        var pool = new DexPool(MergeTouch.OPS);
        for (var cls : expected.values()) pool.internClass(cls);
        var store = new FileDataStore(new File(args[3]));
        try { pool.writeTo(store); } finally { store.close(); }
        var result = DexFileFactory.loadDexFile(args[3], MergeTouch.OPS);
        var path = new ClassPath(new DexClassProvider(result));
        int checked = 0;
        for (var cls : result.getClasses()) {
            var want = expected.remove(cls.getType());
            if (want == null) throw new AssertionError(cls.getType());
            String original = SerialPatch.render(want);
            // getActionList 的字符串索引从 0xffff 升为 jumbo，多占一字。
            // 仅抵消返回后、位于 01f4 跳表前的一字对齐填充，仍逐条比较整个类。
            if (cls.getType().equals("Lcom/android/server/rms/iaware/feature/MemoryFeature;"))
                original = original.replace("    return-object v0\n\n    nop\n\n    :sswitch_data_0\n    .sparse-switch\n        -0x550edc8b",
                        "    return-object v0\n\n    :sswitch_data_0\n    .sparse-switch\n        -0x550edc8b");
            if (!original.equals(SerialPatch.render(cls))) throw new AssertionError(cls.getType());
            if (!candidate.containsKey(cls.getType())) continue;
            for (var method : cls.getMethods()) {
                var error = new MethodAnalyzer(path, method, null, false).getAnalysisException();
                if (error != null) throw error;
                checked++;
            }
        }
        int outgoing = CheckOutgoing.verify(result);
        if (!expected.isEmpty() || checked != 24 || outgoing != 46607) throw new AssertionError("类差额=" + expected.size() + " 方法=" + checked + " 调用=" + outgoing);
        System.out.println("双击候选回读核对 5749 个类，分析 " + checked + " 个方法，核对 " + outgoing + " 个调用参数区");
    }
}
