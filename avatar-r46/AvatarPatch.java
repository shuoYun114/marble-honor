import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.Opcode;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.builder.MutableMethodImplementation;
import com.android.tools.smali.dexlib2.builder.instruction.BuilderInstruction11x;
import com.android.tools.smali.dexlib2.builder.instruction.BuilderInstruction35c;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.iface.Method;
import com.android.tools.smali.dexlib2.immutable.ImmutableClassDef;
import com.android.tools.smali.dexlib2.immutable.ImmutableMethod;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import java.io.File;
import java.util.ArrayList;
import java.util.HashMap;

// 只在原有超时判断已经决定检查续跑资格时，用原寄存器 v1 传入和接收原因。
class AvatarPatch {
    static final String OWNER = "Lcom/android/server/job/JobServiceContext;";
    static final String METHOD = OWNER + "->marbleAvatarStopReason(Ljava/lang/String;)Ljava/lang/String;";
    static final String CHECK = "Lcom/android/server/job/JobConcurrencyManager;->shouldStopRunningJobLocked("
        + OWNER + ")Ljava/lang/String;";

    static Method update(Method m, Method helper, boolean reverse) {
        var code = new MutableMethodImplementation(m.getImplementation());
        var instructions = code.getInstructions();
        int start = -1;
        for (int i = 0; i < instructions.size(); i++) {
            if (instructions.get(i) instanceof BuilderInstruction35c call
                    && call.getReference().toString().equals(CHECK)) {
                if (start != -1 || code.getRegisterCount() != 11 || call.getRegisterD() != 10
                        || call.getOpcode() != Opcode.INVOKE_VIRTUAL
                        || !(instructions.get(i + 1) instanceof BuilderInstruction11x result)
                        || result.getOpcode() != Opcode.MOVE_RESULT_OBJECT || result.getRegisterA() != 1) {
                    throw new IllegalStateException("续跑条件或寄存器不符");
                }
                start = i + 2;
            }
        }
        if (start < 0) throw new IllegalStateException("缺少原始任务续跑判断");
        if (reverse) {
            var call = (BuilderInstruction35c) instructions.get(start);
            var result = (BuilderInstruction11x) instructions.get(start + 1);
            if (call.getOpcode() != Opcode.INVOKE_DIRECT || !call.getReference().toString().equals(METHOD)
                    || call.getRegisterCount() != 2 || call.getRegisterC() != 10 || call.getRegisterD() != 1
                    || result.getOpcode() != Opcode.MOVE_RESULT_OBJECT || result.getRegisterA() != 1) {
                throw new IllegalStateException("回读调用不符");
            }
            code.removeInstruction(start + 1);
            code.removeInstruction(start);
        } else {
            if (instructions.get(start).getOpcode() != Opcode.IF_EQZ) throw new IllegalStateException("缺少原始分支");
            code.addInstruction(start, new BuilderInstruction35c(Opcode.INVOKE_DIRECT, 2, 10, 1, 0, 0, 0, helper));
            code.addInstruction(start + 1, new BuilderInstruction11x(Opcode.MOVE_RESULT_OBJECT, 1));
        }
        return new ImmutableMethod(m.getDefiningClass(), m.getName(), m.getParameters(), m.getReturnType(),
            m.getAccessFlags(), m.getAnnotations(), m.getHiddenApiRestrictions(), code);
    }

    static ClassDef edit(ClassDef cls, Method helper, boolean reverse) {
        var methods = new ArrayList<Method>();
        int changed = 0, removed = 0;
        for (Method m : cls.getMethods()) {
            if (m.toString().equals(METHOD)) {
                removed++;
                continue;
            }
            if (m.toString().equals(OWNER + "->handleOpTimeoutLocked()V")) {
                changed++;
                m = update(m, helper, reverse);
            }
            methods.add(m);
        }
        if (changed != 1 || removed != (reverse ? 1 : 0)) throw new IllegalStateException("目标方法数异常");
        if (!reverse) methods.add(helper);
        return new ImmutableClassDef(cls.getType(), cls.getAccessFlags(), cls.getSuperclass(), cls.getInterfaces(),
            cls.getSourceFile(), cls.getAnnotations(), cls.getFields(), methods);
    }

    public static void main(String[] args) throws Exception {
        var ops = Opcodes.forDexVersion(39);
        var source = DexFileFactory.loadDexFile(args[0], ops);
        var patch = DexFileFactory.loadDexFile(args[1], ops);
        Method helper = null;
        for (var cls : patch.getClasses()) {
            for (var m : cls.getMethods()) if (m.toString().equals(METHOD)) helper = m;
        }
        if (helper == null || helper.getAccessFlags() != 2) throw new IllegalStateException("需私有实例方法");
        var pool = new DexPool(ops);
        for (ClassDef cls : source.getClasses()) {
            pool.internClass(cls.getType().equals(OWNER) ? edit(cls, helper, false) : cls);
        }
        var out = new FileDataStore(new File(args[2]));
        try { pool.writeTo(out); } finally { out.close(); }
        var after = new HashMap<String, ClassDef>();
        for (var cls : DexFileFactory.loadDexFile(args[2], ops).getClasses()) after.put(cls.getType(), cls);
        if (!after.containsKey(OWNER)) throw new IllegalStateException("缺少 JobServiceContext");
        for (ClassDef cls : source.getClasses()) {
            var other = after.remove(cls.getType());
            if (cls.getType().equals(OWNER)) other = edit(other, helper, true);
            if (!CheckTouch.render(cls).equals(CheckTouch.render(other))
                    && !CheckTouch.render(CheckTouch.withDefaults(cls)).equals(CheckTouch.render(CheckTouch.withDefaults(other)))) {
                throw new IllegalStateException("额外变化：" + cls.getType());
            }
        }
        if (!after.isEmpty()) throw new IllegalStateException("禁止引入额外类");
        System.out.println("头像任务补丁已核对 " + source.getClasses().size() + " 个类");
    }
}
