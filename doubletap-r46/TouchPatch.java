import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.iface.Method;
import com.android.tools.smali.dexlib2.immutable.ImmutableClassDef;
import com.android.tools.smali.dexlib2.immutable.ImmutableMethod;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import com.android.tools.smali.smali.Smali;
import com.android.tools.smali.smali.SmaliOptions;
import java.io.File;
import java.util.ArrayList;

// 原 DEX 没有 HwBinder 方法引用。用本地 JADX 的 dexlib2 重排索引，保留原方法元数据。
class TouchPatch {
    public static void main(String[] args) throws Exception {
        var options = new SmaliOptions();
        options.apiLevel = 28;
        options.jobs = 1;
        options.outputDexFile = args[1];
        if (!Smali.assemble(options, args[0])) throw new IllegalStateException("手势代码汇编失败");
        var opcodes = Opcodes.forDexVersion(39);
        var patch = DexFileFactory.loadDexFile(args[1], opcodes);
        var body = patch.getClasses().iterator().next().getMethods().iterator().next();
        var source = DexFileFactory.loadDexFile(args[2], opcodes);
        var pool = new DexPool(opcodes);
        int changed = 0;
        for (ClassDef cls : source.getClasses()) {
            if (!cls.getType().equals(body.getDefiningClass())) {
                pool.internClass(cls);
                continue;
            }
            var methods = new ArrayList<Method>();
            for (Method m : cls.getMethods()) {
                if (m.equals(body)) {
                    changed++;
                    m = new ImmutableMethod(m.getDefiningClass(), m.getName(), m.getParameters(),
                        m.getReturnType(), m.getAccessFlags(), m.getAnnotations(),
                        m.getHiddenApiRestrictions(), body.getImplementation());
                }
                methods.add(m);
            }
            pool.internClass(new ImmutableClassDef(cls.getType(), cls.getAccessFlags(), cls.getSuperclass(),
                cls.getInterfaces(), cls.getSourceFile(), cls.getAnnotations(), cls.getFields(), methods));
        }
        if (changed != 1) throw new IllegalStateException("手势方法匹配数：" + changed);
        var output = new FileDataStore(new File(args[3]));
        try {
            pool.writeTo(output);
        } finally {
            output.close();
        }
    }
}
