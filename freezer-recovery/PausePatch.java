import com.android.tools.smali.dexlib2.*;
import com.android.tools.smali.dexlib2.builder.*;
import com.android.tools.smali.dexlib2.builder.instruction.*;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.immutable.*;
import com.android.tools.smali.dexlib2.immutable.reference.*;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import java.io.File;
import java.util.*;
import static com.android.tools.smali.dexlib2.Opcode.*;

// 输入是已校验的冻结切换候选。只改两处类，额外引入每次请求私有的暂停对象。
class PausePatch {
    static final String AM = "Lcom/android/server/am/";
    static final String AMS = AM + "ActivityManagerService;";
    static final String DEFER = AM + "ApplicationThreadDeferred;";
    static final String PAUSE = AM + "MarblePause;";
    static final String THREAD = "Landroid/app/IApplicationThread;";
    static final String CALLBACK = "Landroid/os/RemoteCallback;";
    static final String CHECK = "marbleNativeThread";
    static final Opcodes OPS = Opcodes.forDexVersion(39);

    // 在所属类内读取私有字段，避免反射和放宽字段可见性。
    static Method checkThread() {
        var b = new MutableMethodImplementation(2);
        b.addInstruction(new BuilderInstruction22c(IGET_OBJECT, 0, 1, new ImmutableFieldReference(DEFER, "mBase", THREAD)));
        b.addInstruction(new BuilderInstruction22c(INSTANCE_OF, 0, 0,
            new ImmutableTypeReference(AM + "NativeApplicationThreadWrapper;")));
        b.addInstruction(new BuilderInstruction11x(RETURN, 0));
        return new ImmutableMethod(DEFER, CHECK, List.of(), "Z", 0x10, Set.of(), Set.of(), b);
    }

    static Method dispatch(Method original) {
        var code = new MutableMethodImplementation(original.getImplementation());
        var init = new ImmutableMethodReference(PAUSE, "<init>", List.of(AM+"CachedAppOptimizer;", CALLBACK, THREAD), "V");
        // v0 先为优化器，构造后改为暂停对象。失败处理使用它，v11 留给异常。
        code.replaceInstruction(Toggle.at(code, 0xa8, INVOKE_VIRTUAL), new BuilderInstruction35c(
            INVOKE_VIRTUAL, 1, 0, 0, 0, 0, 0, new ImmutableMethodReference(PAUSE, "run", List.of(), "V")));
        code.replaceInstruction(Toggle.at(code, 0x52, INVOKE_VIRTUAL), new BuilderInstruction35c(
            INVOKE_VIRTUAL, 1, 0, 0, 0, 0, 0, new ImmutableMethodReference(PAUSE, "begin", List.of(), "V")));
        code.replaceInstruction(Toggle.at(code, 0x37, INVOKE_DIRECT), new BuilderInstruction35c(
            INVOKE_DIRECT, 4, 11, 0, 12, 2, 0, init));
        code.replaceInstruction(Toggle.at(code, 0x33, NEW_INSTANCE), new BuilderInstruction21c(
            NEW_INSTANCE, 11, new ImmutableTypeReference(PAUSE)));
        code.addInstruction(Toggle.at(code, 0x3a, CONST_4), new BuilderInstruction12x(MOVE_OBJECT, 0, 11));
        // getThread 的声明返回接口，先检查封装类型以保留其他实现。
        int index = Toggle.at(code, 0x29, INSTANCE_OF);
        var originalCheck = code.newLabelForIndex(index);
        var reject = code.newLabelForIndex(Toggle.at(code, 0x63, NEW_INSTANCE));
        code.addInstruction(index++, new BuilderInstruction22c(INSTANCE_OF, 12, 2, new ImmutableTypeReference(DEFER)));
        code.addInstruction(index++, new BuilderInstruction21t(IF_EQZ, 12, originalCheck));
        code.addInstruction(index++, new BuilderInstruction12x(MOVE_OBJECT, 12, 2));
        code.addInstruction(index++, new BuilderInstruction21c(CHECK_CAST, 12, new ImmutableTypeReference(DEFER)));
        code.addInstruction(index++, new BuilderInstruction35c(INVOKE_VIRTUAL, 1, 12, 0, 0, 0, 0,
            new ImmutableMethodReference(DEFER, CHECK, List.of(), "Z")));
        code.addInstruction(index++, new BuilderInstruction11x(MOVE_RESULT, 12));
        code.addInstruction(index, new BuilderInstruction21t(IF_NEZ, 12, reject));
        return new ImmutableMethod(AMS, original.getName(), original.getParameters(), original.getReturnType(),
            original.getAccessFlags(), original.getAnnotations(), original.getHiddenApiRestrictions(), code);
    }

    static ClassDef edit(ClassDef cls) {
        var methods = new ArrayList<Method>();
        int edits = 0;
        for (Method method : cls.getMethods()) {
            if (method.getName().equals(CHECK)) throw new AssertionError(CHECK);
            if (cls.getType().equals(AMS) && method.getName().equals("dumpHeap")) {
                method = dispatch(method);
                edits++;
            }
            methods.add(method);
        }
        if (cls.getType().equals(DEFER)) { methods.add(checkThread()); edits++; }
        if (edits != 1) throw new AssertionError(cls.getType());
        return new ImmutableClassDef(cls.getType(), cls.getAccessFlags(), cls.getSuperclass(), cls.getInterfaces(),
            cls.getSourceFile(), cls.getAnnotations(), cls.getFields(), methods);
    }

    public static void main(String[] a) throws Exception {
        var expected = new LinkedHashMap<String,ClassDef>();
        for (var cls : DexFileFactory.loadDexFile(a[0], OPS).getClasses())
            expected.put(cls.getType(), Set.of(AMS, DEFER).contains(cls.getType()) ? edit(cls) : cls);
        var helper = DexFileFactory.loadDexFile(a[1], OPS).getClasses();
        if (helper.size()!=1 || !helper.iterator().next().getType().equals(PAUSE) || expected.containsKey(PAUSE)
                || !expected.keySet().containsAll(Set.of(AMS,DEFER)) || expected.size()!=6450) throw new AssertionError();
        expected.put(PAUSE, helper.iterator().next());
        var pool = new DexPool(OPS);
        for (var cls : expected.values()) pool.internClass(cls);
        var store = new FileDataStore(new File(a[2]));
        try { pool.writeTo(store); } finally { store.close(); }
        for (var cls : DexFileFactory.loadDexFile(a[2], OPS).getClasses()) {
            var want = expected.remove(cls.getType());
            if (want == null || !CheckTouch.render(want).equals(CheckTouch.render(cls))) throw new AssertionError(cls.getType());
        }
        if (!expected.isEmpty()) throw new AssertionError(expected.keySet());
        System.out.println("恢复补丁已核对 6451 个类");
    }
}
