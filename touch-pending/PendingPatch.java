import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.analysis.ClassPath;
import com.android.tools.smali.dexlib2.analysis.DexClassProvider;
import com.android.tools.smali.dexlib2.analysis.MethodAnalyzer;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import java.io.File;
import java.util.Set;

// 先用同一工具链复编旧类，与 r58 对照。只替换该类，保留原有调用方及权限校验。
class PendingPatch {
    public static void main(String[] args) throws Exception {
        var expected = MergeTouch.read(args[0]);
        var baseline = MergeTouch.read(args[1]);
        var candidate = MergeTouch.read(args[2]);
        String type = MergeTouch.HELPER;
        if (expected.size() != 5748 || !baseline.keySet().equals(Set.of(type)) ||
            !candidate.keySet().equals(Set.of(type)) ||
            !SerialPatch.render(expected.get(type)).equals(SerialPatch.render(baseline.get(type))))
            throw new AssertionError("r58 双击基线与复编结果不符");
        expected.put(type, candidate.get(type));
        var pool = new DexPool(MergeTouch.OPS);
        for (var cls : expected.values()) pool.internClass(cls);
        var store = new FileDataStore(new File(args[3]));
        try { pool.writeTo(store); } finally { store.close(); }
        var result = DexFileFactory.loadDexFile(args[3], MergeTouch.OPS);
        var path = new ClassPath(new DexClassProvider(result));
        int checked = 0;
        for (var cls : result.getClasses()) {
            var want = expected.remove(cls.getType());
            if (want == null || !SerialPatch.render(want).equals(SerialPatch.render(cls)))
                throw new AssertionError(cls.getType());
            if (!type.equals(cls.getType())) continue;
            for (var method : cls.getMethods()) {
                var error = new MethodAnalyzer(path, method, null, false).getAnalysisException();
                if (error != null) throw error;
                checked++;
            }
        }
        int outgoing = CheckOutgoing.verify(result);
        if (!expected.isEmpty() || checked != 12 || outgoing != 46595) throw new AssertionError();
        System.out.println("双击候选回读核对 5748 个类，分析 " + checked + " 个方法，核对 " + outgoing + " 个调用参数区");
    }
}
