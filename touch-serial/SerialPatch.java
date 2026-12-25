import com.android.tools.smali.dexlib2.analysis.*;
import com.android.tools.smali.dexlib2.*;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.immutable.*;
import com.android.tools.smali.dexlib2.builder.*;
import com.android.tools.smali.dexlib2.builder.instruction.BuilderInstruction35c;
import com.android.tools.smali.dexlib2.iface.instruction.ReferenceInstruction;
import static com.android.tools.smali.dexlib2.Opcode.*;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import java.io.File;
import java.util.*;

// 替换移植时新增的 MarbleTouch 和启动广播中的同步读取。保留权限、保护套和切用户处理。
class SerialPatch {
    static final String RECEIVER = "Lcom/android/server/policy/EasyWakeUpManager$1;";

    static final String MANAGER = "Lcom/android/server/policy/EasyWakeUpManager;";

    static ClassDef patchEntry(ClassDef receiver, ClassDef helper) {
        Method manual = null;
        for (var m : helper.getMethods()) if (m.toString().endsWith("->manual(Landroid/content/Context;I)V")) manual = m;
        if (manual == null) throw new AssertionError("缺少手动开关入口");
        Method restore = null;
        for (var m : helper.getMethods()) if (m.toString().endsWith("->restore(Landroid/content/Context;)V")) restore = m;
        if (restore == null) throw new AssertionError("缺少开机恢复入口");
        var methods = new ArrayList<Method>();
        int edited = 0;
        for (var m : receiver.getMethods()) {
            if (receiver.getType().equals(MANAGER) && m.getName().equals("setEasyWakeUpFlag")) {
                var body = new MutableMethodImplementation(m.getImplementation());
                var ins = body.getInstructions();
                // 保留原权限校验、日志、路径查询和返回值。在原调用点把 v0 从路径改为 Context。
                int call = ins.size() - 3;
                if (body.getRegisterCount() != 5 || ins.get(call).getLocation().getCodeAddress() != 0x22 ||
                    !((ReferenceInstruction)ins.get(0)).getReference().toString().endsWith("->mContext:Landroid/content/Context;") ||
                    !((ReferenceInstruction)ins.get(call)).getReference().toString().endsWith("->setGestureValue(Ljava/lang/String;I)V"))
                    throw new AssertionError(m);
                var context = ((ReferenceInstruction)ins.get(0)).getReference();
                body.replaceInstruction(call, new BuilderInstruction35c(INVOKE_STATIC, 2, 0, 4, 0, 0, 0, manual));
                body.addInstruction(call, new com.android.tools.smali.dexlib2.builder.instruction.BuilderInstruction22c(IGET_OBJECT, 0, 3, context));
                m = new ImmutableMethod(MANAGER, m.getName(), m.getParameters(), m.getReturnType(),
                        m.getAccessFlags(), m.getAnnotations(), m.getHiddenApiRestrictions(), body);
                edited++;
            } else if (receiver.getType().equals(RECEIVER) && m.getName().equals("onReceive")) {
                var body = new MutableMethodImplementation(m.getImplementation());
                var ins = body.getInstructions();
                var index = new HashMap<Integer,Integer>();
                for (var op : ins) index.put(op.getLocation().getCodeAddress(),op.getLocation().getIndex());
                var read = (ReferenceInstruction)ins.get(index.get(0x22));
                var apply = (ReferenceInstruction)ins.get(index.get(0x31));
                if (body.getRegisterCount() != 6 || ins.get(index.get(0x17)).getOpcode() != IF_EQZ ||
                    !read.getReference().toString().contains("Settings$Secure;->getIntForUser(") ||
                    !apply.getReference().toString().contains("EasyWakeUpManager;->setGestureValue(") ||
                    ins.get(index.get(0x34)).getOpcode() != RETURN_VOID) throw new AssertionError(m);
                // 0019..0033 为旧开机读取与下发块。p1 是 Context，保留两侧原分支标签及空判断。
                int first = index.get(0x19);
                for (int i = index.get(0x34)-1; i > first; --i) body.removeInstruction(i);
                body.replaceInstruction(first, new BuilderInstruction35c(INVOKE_STATIC, 1, 4, 0, 0, 0, 0, restore));
                m = new ImmutableMethod(RECEIVER, m.getName(), m.getParameters(), m.getReturnType(),
                        m.getAccessFlags(), m.getAnnotations(), m.getHiddenApiRestrictions(), body);
                edited++;
            }
            methods.add(m);
        }
        if (edited != 1) throw new AssertionError("接收入口数量不匹配");
        return new ImmutableClassDef(receiver.getType(), receiver.getAccessFlags(), receiver.getSuperclass(), receiver.getInterfaces(),
                receiver.getSourceFile(), receiver.getAnnotations(), receiver.getFields(), methods);
    }

    static String render(ClassDef cls) throws Exception {
        var text = new java.io.StringWriter();
        var options = new com.android.tools.smali.baksmali.BaksmaliOptions();
        options.accessorComments = false;
        options.sequentialLabels = true;
        try (var writer = new com.android.tools.smali.baksmali.formatter.BaksmaliWriter(text)) {
            new com.android.tools.smali.baksmali.Adaptors.ClassDefinition(options, cls).writeTo(writer);
        }
        return text.toString().replace("\n    const-string/jumbo ", "\n    const-string ");
    }
    public static void main(String[] args) throws Exception {
        var expected = MergeTouch.read(args[0]);
        var additions = MergeTouch.read(args[1]);
        String type = MergeTouch.HELPER;
        if (expected.size() != 5748 || !expected.containsKey(type) || !additions.keySet().equals(Set.of(type)))
            throw new AssertionError();
        expected.put(type, additions.get(type));
        for (var owner : List.of(RECEIVER, MANAGER))
            expected.put(owner, patchEntry(expected.get(owner), additions.get(type)));
        var pool = new DexPool(MergeTouch.OPS);
        for (var c : expected.values()) pool.internClass(c);
        var store = new FileDataStore(new File(args[2]));
        try { pool.writeTo(store); } finally { store.close(); }
        var dex = DexFileFactory.loadDexFile(args[2], MergeTouch.OPS);
        var path = new ClassPath(new DexClassProvider(dex));
        int checked = 0;
        for (var c : dex.getClasses()) {
            var want = expected.remove(c.getType());
            if (want == null || !render(want).equals(render(c))) throw new AssertionError(c.getType());
            if (type.equals(c.getType()) || RECEIVER.equals(c.getType()) || MANAGER.equals(c.getType())) for (var method : c.getMethods()) {
                if (MANAGER.equals(c.getType()) && !method.getName().equals("setEasyWakeUpFlag")) continue;
                if (RECEIVER.equals(c.getType()) && !method.getName().equals("onReceive")) continue;
                var error = new MethodAnalyzer(path, method, null, false).getAnalysisException();
                if (error != null) throw error;
                checked++;
            }
        }
        if (!expected.isEmpty() || checked != 13) throw new AssertionError();
        System.out.println("双击串行下发核对 5748 个类，分析 " + checked + " 个方法");
    }
}
