import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.analysis.ClassPath;
import com.android.tools.smali.dexlib2.analysis.DexClassProvider;
import com.android.tools.smali.dexlib2.analysis.MethodAnalyzer;
import java.util.HashSet;
import java.util.Set;

class VerifyFreeze {
    public static void main(String[] args) throws Exception {
        var dex = DexFileFactory.loadDexFile(args[0], Opcodes.forApi(35));
        var path = new ClassPath(new DexClassProvider(dex));
        var wanted = new HashSet<>(Set.of("AwareAppFreezeMng.handleToFreezeInner",
                "HnFrozenAppService.connectPgedBinder", "HnFrozenAppService.checkWaitingBinder"));
        for (var cls : dex.getClasses()) {
            String type = cls.getType();
            String simple = type.substring(type.lastIndexOf('/') + 1,type.length() - 1);
            if (!(simple.equals("AwareAppFreezeMng") || simple.equals("HnFrozenAppService"))) continue;
            for (var method : cls.getMethods()) {
                String name = simple + "." + method.getName();
                if (!wanted.remove(name)) continue;
                var analyzer = new MethodAnalyzer(path, method, null, false);
                if (analyzer.getAnalysisException() != null) throw analyzer.getAnalysisException();
                System.out.println(name + " verified, " + analyzer.getAnalyzedInstructions().size() + " instructions");
            }
        }
        if (!wanted.isEmpty()) throw new AssertionError(wanted);
    }
}
