import com.android.tools.smali.dexlib2.*;
import com.android.tools.smali.dexlib2.builder.*;
import com.android.tools.smali.dexlib2.builder.instruction.*;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.iface.instruction.ReferenceInstruction;
import com.android.tools.smali.dexlib2.immutable.*;
import com.android.tools.smali.dexlib2.analysis.*;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import com.android.tools.smali.smali.Smali;
import com.android.tools.smali.smali.SmaliOptions;
import java.util.*;
import static com.android.tools.smali.dexlib2.Opcode.*;

// 保留厂商的记录创建、注销、模式选择及特殊文件处理。只在已核对的槽位入口判断归属。
class CardPatch {
    static final String ROOT = "Lcom/android/internal/telephony/";
    static final String MANAGER = ROOT + "HwCarrierConfigCardManager;";
    static final String SIM = ROOT + "uicc/HwSIMRecords";
    static final String RECORD = SIM + ";";
    static final String HANDLER = SIM + "$2;";
    static final String CHECKER = SIM + "$GlobalChecker;";
    static final String RUIM = ROOT + "uicc/HwRuimRecords;";
    static final String BASE = ROOT + "uicc/HwIccRecordsEx;";
    static final String CARD = ROOT + "HwCarrierConfigCardRecord;";
    static final Map<String,Set<String>> TARGETS = Map.of(
        MANAGER, Set.of("reportIccRecordInstance", "destory", "requestSpecialFile"), CARD, Set.of(),
        HANDLER, Set.of("handleMessage"), CHECKER, Set.of("updateCarrierFileIfNeed"),
        BASE, Set.of(), RUIM, Set.of("updateCarrierFile", "getCdmaGsmImsiFail"),
        RECORD, Set.of("updateCarrierFile", "loadSpecialPathFile"));
    static final Set<HiddenApiRestriction> HIDDEN = Set.of(HiddenApiRestriction.BLACKLIST);
    static final int FLAGS = AccessFlags.PUBLIC.getValue() | AccessFlags.VOLATILE.getValue();
    static final ImmutableField RETIRED = new ImmutableField(BASE, "marbleRetired", "Z", FLAGS, null, Set.of(), HIDDEN);
    static final ImmutableField PENDING = new ImmutableField(RECORD, "marblePending",
        "Ljava/util/concurrent/ConcurrentHashMap;", AccessFlags.PRIVATE.getValue() | AccessFlags.VOLATILE.getValue(),
        null, Set.of(), HIDDEN);

    static int at(MutableMethodImplementation code, int pc, Opcode opcode) {
        for (var inst : code.getInstructions()) {
            if (inst.getLocation().getCodeAddress() != pc) continue;
            if (inst.getOpcode() != opcode) throw new AssertionError(inst.getOpcode());
            return inst.getLocation().getIndex();
        }
        throw new AssertionError(pc);
    }

    static void insert(MutableMethodImplementation code, int i, BuilderInstruction... ops) {
        for (var op : ops) code.addInstruction(i++, op);
    }

    static BuilderInstruction owns(Method owner, int manager, int slot, int sim) {
        return new BuilderInstruction35c(INVOKE_VIRTUAL, 3, manager, slot, sim, 0, 0, owner);
    }

    static Method patch(Method m, Map<String,Method> helpers) {
        var owner = helpers.get("marbleAllowsRecord");
        var code = new MutableMethodImplementation(m.getImplementation());
        switch (m.getName()) {
            case "reportIccRecordInstance": {
                // 分别在两种实例通过类型检查后、写入数组前核实旧实例。保持数组和原布尔常量。
                for (int pc : new int[]{0x26, 0x13})
                    insert(code, at(code, pc, MOVE_OBJECT), new BuilderInstruction35c(INVOKE_DIRECT,
                        3, 3, 4, 5, 0, 0, helpers.get("marblePrepareRecord")));
                break;
            }
            case "requestSpecialFile": {
                // 0016 是通过原有空卡检查后的跳转目标，v2 保存已验证的对象。
                insert(code, at(code, 0x18, APUT), new BuilderInstruction35c(INVOKE_VIRTUAL,
                    1, 2, 0, 0, 0, 0, helpers.get("marbleStartBatch")));
                insert(code, at(code, 0x13, IF_NEZ), new BuilderInstruction12x(MOVE_OBJECT, 2, 0));
                break;
            }
            case "loadSpecialPathFile": {
                int i = at(code, 0x6b, IGET_OBJECT);
                var keep = code.newLabelForIndex(i);
                insert(code, i, new BuilderInstruction11n(CONST_4, 7, 4),
                    new BuilderInstruction22t(IF_NE, 15, 7, keep),
                    new BuilderInstruction35c(INVOKE_DIRECT, 2, 12, 6, 0, 0, 0, helpers.get("marbleEnqueue")));
                break;
            }
            case "destory": {
                // 保留停用订阅广播中传 null 的原有行为。两种记录都先核实归属。
                int i = at(code, 0x11, IF_NE);
                var original = code.newLabelForIndex(i);
                insert(code, i, new BuilderInstruction21t(IF_EQZ, 5, original), owns(owner, 3, 4, 5),
                    new BuilderInstruction11x(MOVE_RESULT, 2), new BuilderInstruction21t(IF_NEZ, 2, original),
                    new BuilderInstruction10x(RETURN_VOID));
                break;
            }
            case "getCdmaGsmImsiFail": {
                var end = code.newLabelForIndex(at(code, 0x1d, RETURN_VOID));
                insert(code, at(code, 0x11, CONST_4), owns(owner, 1, 2, 4),
                    new BuilderInstruction11x(MOVE_RESULT, 3), new BuilderInstruction21t(IF_EQZ, 3, end));
                break;
            }
            case "handleMessage": {
                // 仅事件 4 进入 001e，保留 packed-switch 的原目标，在原 iget-object 后插入。
                // v0 是原消息的 obj，v3 是 finally 中的加载计数标志，两者均不复用。
                var end = code.newLabelForIndex(at(code, 0x17d, IF_EQZ));
                var outer = ((ReferenceInstruction)code.getInstructions().get(at(code, 9, IGET_OBJECT))).getReference();
                var mgr = ((ReferenceInstruction)code.getInstructions().get(at(code, 0x71, IGET_OBJECT))).getReference();
                var slot = ((ReferenceInstruction)code.getInstructions().get(at(code, 0x75, INVOKE_VIRTUAL))).getReference();
                // 0028 是分支目标，保留其 getException 调用及 v5 返回值。成功和异常共用一次性消费。
                insert(code, at(code, 0x2c, CONST_STRING),
                    new BuilderInstruction22c(IGET_OBJECT, 6, 1, outer),
                    new BuilderInstruction35c(INVOKE_VIRTUAL, 2, 6, 2, 0, 0, 0, helpers.get("marbleConsume")),
                    new BuilderInstruction11x(MOVE_RESULT, 7), new BuilderInstruction21t(IF_EQZ, 7, end));
                insert(code, at(code, 0x20, INVOKE_STATIC),
                    new BuilderInstruction22c(IGET_OBJECT, 5, 1, outer),
                    new BuilderInstruction22c(IGET_OBJECT, 6, 5, mgr),
                    new BuilderInstruction35c(INVOKE_VIRTUAL, 1, 5, 0, 0, 0, 0, slot),
                    new BuilderInstruction11x(MOVE_RESULT, 7), owns(helpers.get("marbleCurrentSim"), 6, 7, 5),
                    new BuilderInstruction11x(MOVE_RESULT, 7), new BuilderInstruction21t(IF_EQZ, 7, end));
                break;
            }
            case "updateCarrierFile": {
                var end = code.newLabelForIndex(at(code, 5, RETURN_VOID));
                insert(code, at(code, 2, INVOKE_VIRTUAL), owns(owner, 0, 2, 1),
                    new BuilderInstruction11x(MOVE_RESULT, 1), new BuilderInstruction21t(IF_EQZ, 1, end));
                break;
            }
            case "updateCarrierFileIfNeed": {
                // v1 尚为外层对象，先暂存到 v2，之后按原流程取 IIccRecordsInner。
                var end = code.newLabelForIndex(at(code, 0x15, RETURN_VOID));
                insert(code, at(code, 0x10, IGET_OBJECT), owns(owner, 0, 1, 2),
                    new BuilderInstruction11x(MOVE_RESULT, 2), new BuilderInstruction21t(IF_EQZ, 2, end));
                insert(code, at(code, 0xc, INVOKE_VIRTUAL), new BuilderInstruction12x(MOVE_OBJECT, 2, 1));
                break;
            }
            default: throw new AssertionError(m);
        }
        return new ImmutableMethod(m.getDefiningClass(), m.getName(), m.getParameters(), m.getReturnType(),
            m.getAccessFlags(), m.getAnnotations(), m.getHiddenApiRestrictions(), code);
    }

    static Map<String,Set<HiddenApiRestriction>> policies(ClassDef c) {
        var result = new HashMap<String,Set<HiddenApiRestriction>>();
        for (var f : c.getFields()) result.put(f.toString(), f.getHiddenApiRestrictions());
        for (var m : c.getMethods()) result.put(m.toString(), m.getHiddenApiRestrictions());
        return result;
    }

    static String render(ClassDef c) throws Exception {
        // end/restart local 在磁盘上只有寄存器号。忽略反汇编器根据上一条 local 恢复的行尾注释。
        return CheckTouch.render(c).replaceAll("(?m)^( +\\.(?:end|restart) local v[0-9]+) +# .*$", "$1");
    }

    public static void main(String[] args) throws Exception {
        var options = new SmaliOptions();
        options.apiLevel = 28;
        options.jobs = 1;
        options.outputDexFile = args[1];
        if (!Smali.assemble(options, args[0], args[4], args[5], args[6])) throw new AssertionError("归属检查汇编失败");
        var ops = Opcodes.forDexVersion(39);
        var helpers = new HashMap<String,Method>();
        for (var cls : DexFileFactory.loadDexFile(args[1], ops).getClasses()) {
            for (var h : cls.getMethods()) {
                helpers.put(h.getName(), new ImmutableMethod(h.getDefiningClass(), h.getName(), h.getParameters(),
                    h.getReturnType(), h.getAccessFlags(), h.getAnnotations(), HIDDEN, h.getImplementation()));
            }
        }
        if (!helpers.keySet().equals(Set.of("marbleAllowsRecord", "marblePrepareRecord", "marbleClearPolicy",
                "marbleCurrentSim", "marbleResetGsm", "marbleResetCdma", "marbleProfile", "marbleStartBatch", "marbleEnqueue", "marbleConsume")))
            throw new AssertionError(helpers.keySet());
        var source = DexFileFactory.loadDexFile(args[2], ops);
        var pool = new DexPool(ops);
        var expected = new HashMap<String,ClassDef>();
        for (var row : source.getClasses()) {
            ClassDef c = ImmutableClassDef.of(row);
            String type = c.getType();
            if (TARGETS.containsKey(type)) {
                var methods = new ArrayList<Method>();
                for (var h : helpers.values()) if (type.equals(h.getDefiningClass())) methods.add(h);
                var fields = new ArrayList<Field>();
                for (var f : c.getFields()) fields.add(f);
                if (RECORD.equals(type)) fields.add(PENDING);
                if (BASE.equals(type)) fields.add(RETIRED);
                var targets = new HashSet<>(TARGETS.get(type));
                for (var m : c.getMethods()) {
                    if (targets.remove(m.getName()))
                        m = patch(m, helpers);
                    methods.add(m);
                }
                if (!targets.isEmpty()) throw new AssertionError(type);
                c = new ImmutableClassDef(type, c.getAccessFlags(), c.getSuperclass(), c.getInterfaces(),
                    c.getSourceFile(), c.getAnnotations(), fields, methods);
            }
            expected.put(type, c);
            pool.internClass(c);
        }
        if (expected.size() != 625 || !expected.keySet().containsAll(TARGETS.keySet()) || !expected.containsKey(MANAGER))
            throw new AssertionError("类列表变化");
        var store = new com.android.tools.smali.dexlib2.writer.io.FileDataStore(new java.io.File(args[3]));
        try { pool.writeTo(store); } finally { store.close(); }
        var after = DexFileFactory.loadDexFile(args[3], ops);
        if (CheckOutgoing.verify(after) != 6432) throw new AssertionError("代码项计数不符");
        var cp = new ClassPath(new DexClassProvider(after));
        int analyzed = 0;
        for (var row : after.getClasses()) {
            var c = ImmutableClassDef.of(row);
            var want = expected.remove(c.getType());
            if (want == null || !policies(want).equals(policies(c)) ||
                (!render(want).equals(render(c)) &&
                 !render(CheckTouch.withDefaults(want)).equals(render(CheckTouch.withDefaults(c)))))
                throw new AssertionError(c.getType());
            if (TARGETS.containsKey(c.getType())) for (var m : c.getMethods()) {
                if (TARGETS.get(c.getType()).contains(m.getName()) || helpers.containsKey(m.getName()) ||
                    (MANAGER.equals(c.getType()) && m.getName().equals("addSpecialFileResult"))) {
                    var error = new MethodAnalyzer(cp, m, null, false).getAnalysisException();
                    if (error != null) throw error;
                    analyzed++;
                }
            }
        }
        if (!expected.isEmpty() || analyzed != 20) throw new AssertionError(expected.keySet());
        System.out.println("换卡与回调回读核对 625 个类及全部成员访问策略，分析 20 个方法");
    }
}
