import com.android.tools.smali.baksmali.Baksmali;
import com.android.tools.smali.baksmali.BaksmaliOptions;
import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.analysis.ClassPath;
import com.android.tools.smali.dexlib2.analysis.DexClassProvider;
import com.android.tools.smali.dexlib2.analysis.MethodAnalyzer;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import com.android.tools.smali.smali.Smali;
import com.android.tools.smali.smali.SmaliOptions;
import java.io.File;
import java.util.Arrays;
import java.util.TreeMap;

class SessionDex {
    public static void main(String[] args) throws Exception {
        var opcodes = Opcodes.forDexVersion(39);
        var dex = DexFileFactory.loadDexFile(args[1], opcodes);
        if (args[0].equals("read")) {
            var options = new BaksmaliOptions();
            options.apiLevel = 28;
            options.codeOffsets = true;
            options.accessorComments = false;
            if (!Baksmali.disassembleDexFile(dex, new File(args[2]), 1, options,
                    Arrays.asList(args).subList(3, args.length)))
                throw new AssertionError("人脸会话类反汇编失败");
            return;
        }
        var options = new SmaliOptions();
        options.apiLevel = 28;
        options.jobs = 1;
        options.outputDexFile = args[2];
        if (!Smali.assemble(options, args[3]))
            throw new AssertionError("人脸会话类汇编失败");
        var classes = new TreeMap<String, ClassDef>();
        for (var cls : dex.getClasses()) classes.put(cls.getType(), cls);
        var selected = DexFileFactory.loadDexFile(args[2], opcodes);
        for (var cls : selected.getClasses()) {
            var old = classes.replace(cls.getType(), cls);
            if (old == null || !RadioPatch.policies(cls).entrySet().containsAll(
                    RadioPatch.policies(old).entrySet().stream()
                            .filter(e -> !e.getValue().isEmpty()).toList()))
                throw new AssertionError(cls.getType());
        }
        var pool = new DexPool(opcodes);
        for (var cls : classes.values()) pool.internClass(cls);
        var store = new FileDataStore(new File(args[4]));
        try {
            pool.writeTo(store);
        } finally {
            store.close();
        }

        var result = DexFileFactory.loadDexFile(args[4], opcodes);
        if (args[5].equals("verify")) {
            // 回读整份 DEX，验证未选中的类及原访问策略没有被重新打包改变。
            int count = CheckOutgoing.verify(result);
            for (var cls : result.getClasses()) {
                var want = classes.remove(cls.getType());
                if (want == null || !RadioPatch.policies(want).equals(RadioPatch.policies(cls))
                        || !RadioPatch.render(want).equals(RadioPatch.render(cls)))
                    throw new AssertionError(cls.getType());
            }
            if (!classes.isEmpty()) throw new AssertionError(classes.keySet());
            var path = new ClassPath(new DexClassProvider(result));
            int checked = 0;
            for (var cls : selected.getClasses()) {
                for (var method : cls.getMethods()) {
                    if (method.getImplementation() == null) continue;
                    var error = new MethodAnalyzer(path, method, null, false).getAnalysisException();
                    if (error != null) throw error;
                    checked++;
                }
            }
            System.out.println("人脸会话 DEX 回读通过，核对 " + count + " 个调用参数区，分析 " + checked + " 个方法");
        }
    }
}
