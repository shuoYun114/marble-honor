import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.analysis.*;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import java.util.HashMap;

class VerifyScan {
    // dexlib2 omits trailing zero-valued static initializers in encoded_array.
    static String render(ClassDef cls) throws Exception {
        return RadioPatch.render(cls).replace("\n    const-string/jumbo ", "\n    const-string ")
                .replaceAll("(?m)^(\\.field .* static .*:Z) = false$", "$1");
    }

    public static void main(String[] args) throws Exception {
        var ops = Opcodes.forDexVersion(39);
        var expected = new HashMap<String, ClassDef>();
        for (var cls : DexFileFactory.loadDexFile(args[0], ops).getClasses())
            expected.put(cls.getType(), cls);
        var selected = DexFileFactory.loadDexFile(args[1], ops).getClasses().iterator().next();
        expected.put(selected.getType(), selected);
        var result = DexFileFactory.loadDexFile(args[2], ops);
        CheckOutgoing.verify(result);
        var path = new ClassPath(new DexClassProvider(result));
        for (var cls : result.getClasses()) {
            var want = expected.remove(cls.getType());
            if (!RadioPatch.policies(want).equals(RadioPatch.policies(cls)) || !render(want).equals(render(cls)))
                throw new AssertionError(cls.getType());
            if (!cls.getType().equals(selected.getType())) continue;
            for (var method : cls.getMethods()) {
                if (!method.getName().equals("addForInitLIInner") && !method.getName().equals("isolateMarbleTsm")) continue;
                var error = new MethodAnalyzer(path, method, null, false).getAnalysisException();
                if (error != null) throw error;
            }
        }
        if (!expected.isEmpty()) throw new AssertionError(expected.keySet());
    }
}
