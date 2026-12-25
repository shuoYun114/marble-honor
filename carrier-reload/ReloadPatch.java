import com.android.tools.smali.dexlib2.*;
import com.android.tools.smali.dexlib2.analysis.*;
import com.android.tools.smali.dexlib2.builder.MutableMethodImplementation;
import com.android.tools.smali.dexlib2.builder.instruction.*;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.immutable.*;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import com.android.tools.smali.smali.Smali;
import com.android.tools.smali.smali.SmaliOptions;
import java.util.*;
import static com.android.tools.smali.dexlib2.Opcode.*;

// 复用已固定的 CardPatch 定位、插入和全类回读工具。输入是 r56 成品，不重跑旧补丁。
class ReloadPatch extends CardPatch {
    static final String RECEIVER = ROOT + "HwCarrierConfigCardManager$1;";
    static final Map<String,Set<String>> EDITS = Map.of(
        RECEIVER, Set.of("onReceive"), MANAGER, Set.of(),
        CARD, Set.of("isCDMAValid", "resetRecords", "marbleResetGsm", "marbleResetCdma"));
    static final ImmutableField HINT = new ImmutableField(CARD, "marbleHintMask", "I",
        AccessFlags.PRIVATE.getValue(), null, Set.of(), HIDDEN);

    static Method edit(Method m, Method invalidate) {
        var code = new MutableMethodImplementation(m.getImplementation());
        switch (m.getName()) {
            case "onReceive": {
                // UPDATE_CARRIER_INFO 循环中清策略后，v3 是 manager，v0 是该轮槽号。
                int i = at(code, 0x161, INVOKE_STATIC);
                var check = (BuilderInstruction35c)code.getInstructions().get(i);
                if (!check.getReference().toString().equals(MANAGER+"->-$$Nest$mcheckSimMatchInfo("+MANAGER+"I)V") ||
                    check.getRegisterC() != 3 || check.getRegisterD() != 0) throw new AssertionError(m);
                insert(code, i, new BuilderInstruction35c(INVOKE_VIRTUAL, 2, 3, 0, 0, 0, 0, invalidate));
                break;
            }
            case "isCDMAValid": {
                // 仅作用于 r51 卡型提示的 0x7a 比较，不改原单模、双模或显式 CDMA 有效分支。
                int i = at(code, 0x14, CONST_16);
                var constant = (BuilderInstruction21s)code.getInstructions().get(i);
                if (constant.getNarrowLiteral() != 0x7a || constant.getRegisterA() != 3) throw new AssertionError(m);
                insert(code, i, new BuilderInstruction22c(IGET, 3, 4, HINT),
                    new BuilderInstruction12x(OR_INT_2ADDR, 0, 3));
                break;
            }
            case "resetRecords": case "marbleResetGsm": case "marbleResetCdma": {
                // 全量及两种同配置换卡均需丢弃此前卡型加载历史。三处首条指令均为 const/4 v0, 0。
                var zero = (BuilderInstruction11n)code.getInstructions().get(at(code, 0, CONST_4));
                if (zero.getNarrowLiteral() != 0 || zero.getRegisterA() != 0 || code.getRegisterCount() != 3)
                    throw new AssertionError(m);
                insert(code, 1, new BuilderInstruction22c(IPUT, 0, 2, HINT));
                break;
            }
            default: throw new AssertionError(m);
        }
        return new ImmutableMethod(m.getDefiningClass(), m.getName(), m.getParameters(), m.getReturnType(),
            m.getAccessFlags(), m.getAnnotations(), m.getHiddenApiRestrictions(), code);
    }

    public static void main(String[] args) throws Exception {
        var opts = new SmaliOptions();
        opts.apiLevel = 28;
        opts.jobs = 1;
        opts.outputDexFile = args[2];
        if (!Smali.assemble(opts, args[3], args[4])) throw new AssertionError("广播更新辅助方法汇编失败");
        var ops = Opcodes.forDexVersion(39);
        var helpers = new HashMap<String,Method>();
        for (var c : DexFileFactory.loadDexFile(args[2], ops).getClasses()) for (var h : c.getMethods()) {
            helpers.put(c.getType(), new ImmutableMethod(c.getType(), h.getName(), h.getParameters(),
                h.getReturnType(), h.getAccessFlags(), h.getAnnotations(), HIDDEN, h.getImplementation()));
        }
        if (!helpers.keySet().equals(Set.of(MANAGER, CARD))) throw new AssertionError(helpers.keySet());
        var expected = new HashMap<String,ClassDef>();
        var pool = new DexPool(ops);
        for (var row : DexFileFactory.loadDexFile(args[0], ops).getClasses()) {
            ClassDef c = ImmutableClassDef.of(row);
            String type = c.getType();
            if (EDITS.containsKey(type)) {
                var methods = new ArrayList<Method>();
                var targets = new HashSet<>(EDITS.get(type));
                for (var m : c.getMethods()) {
                    if (targets.remove(m.getName())) m = edit(m, helpers.get(MANAGER));
                    methods.add(m);
                }
                if (!targets.isEmpty()) throw new AssertionError(targets);
                if (helpers.containsKey(type)) methods.add(helpers.get(type));
                var fields = new ArrayList<Field>();
                for (var f : c.getFields()) fields.add(f);
                if (CARD.equals(type)) fields.add(HINT);
                c = new ImmutableClassDef(type, c.getAccessFlags(), c.getSuperclass(), c.getInterfaces(),
                    c.getSourceFile(), c.getAnnotations(), fields, methods);
            }
            expected.put(type, c);
            pool.internClass(c);
        }
        if (expected.size() != 625 || !expected.keySet().containsAll(EDITS.keySet()))
            throw new AssertionError("类列表不符");
        var store = new FileDataStore(new java.io.File(args[1]));
        try { pool.writeTo(store); } finally { store.close(); }
        var result = DexFileFactory.loadDexFile(args[1], ops);
        if (CheckOutgoing.verify(result) != 6434) throw new AssertionError("代码项计数不符");
        var cp = new ClassPath(new DexClassProvider(result));
        int analyzed = 0;
        for (var row : result.getClasses()) {
            var c = ImmutableClassDef.of(row);
            var want = expected.remove(c.getType());
            if (want == null || !policies(want).equals(policies(c)) ||
                (!render(want).equals(render(c)) &&
                 !render(CheckTouch.withDefaults(want)).equals(render(CheckTouch.withDefaults(c)))))
                throw new AssertionError(c.getType());
            if (EDITS.containsKey(c.getType())) for (var m : c.getMethods()) {
                if (EDITS.get(c.getType()).contains(m.getName()) || m.equals(helpers.get(c.getType()))) {
                    var error = new MethodAnalyzer(cp, m, null, false).getAnalysisException();
                    if (error != null) throw error;
                    analyzed++;
                }
            }
        }
        if (!expected.isEmpty() || analyzed != 7) throw new AssertionError(analyzed);
        System.out.println("运营商策略重查回读核对 625 个类及全部成员访问策略，检查 6434 个代码项，分析 7 个方法");
    }
}
