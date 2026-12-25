import java.util.*;
import com.android.tools.smali.dexlib2.*;
import com.android.tools.smali.dexlib2.analysis.*;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.iface.instruction.Instruction;
import com.android.tools.smali.dexlib2.iface.instruction.formats.Instruction35c;
import com.android.tools.smali.dexlib2.immutable.*;
import com.android.tools.smali.dexlib2.immutable.instruction.*;
import com.android.tools.smali.dexlib2.immutable.reference.*;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import static com.android.tools.smali.dexlib2.Opcode.*;

// r58 的控制器先更新 (pid, uid) 对应的来源位，再派发通知。抛异常不代表操作未提交。
class CommitPatch {
    static final String AM = "Lcom/android/server/am/";
    static final String OPT = AM+"CachedAppOptimizer;";
    static final String SERVICE = AM+"IHnFrozenAppService;";
    static final String REASON = AM+"IHnFrozenAppService$FreezerReason;";
    static final String SET = SERVICE+"->setProcessFrozen(IIZ"+REASON+")I";
    static final String FORCE = SERVICE+"->setProcessUnfrozenForced(II"+REASON+")I";
    static final String EX = "Ljava/lang/Exception;";
    static final int AOSP = 4; // r58 FreezerReason.AOSP.mask()
    static final ImmutableMethodReference STATE = new ImmutableMethodReference(
        SERVICE, "getProcessFreezeState", List.of("I", "I"), "I");
    static final ImmutableMethodReference WARN = new ImmutableMethodReference(
        "Landroid/util/Slog;", "w", List.of("Ljava/lang/String;", "Ljava/lang/Throwable;"), "I");

    // 均为 r58 原始指令地址。两个普通入口按 AOSP 位更新账目。快速解冻只有
    // 所有来源都已撤销才补发事件，未知状态则走原来只解锁、不发事件的出口。
    record Site(int pc, int tag, int frozen, int clear, int unknown, boolean quick) {}
    static final Map<String,List<Site>> TARGETS = Map.of(
        AM+"CachedAppOptimizer$FreezeHandler;->freezeProcess("+AM+"ProcessRecord;I)Z",
            List.of(new Site(0x17c, 0, 0x194, 0x184, 0x1c0, false)),
        OPT+"->unfreezeAppInternalLSP("+AM+"ProcessRecord;IZ)Z",
            List.of(new Site(0x128, 11, 0x158, 0x12b, 0x158, false)),
        OPT+"->unfreezeProcess(II)V",
            List.of(new Site(0x4a, 2, 0x81, 0x69, 0x81, true),
                    new Site(0x54, 2, 0x81, 0x69, 0x81, true)));

    static List<ImmutableExceptionHandler> handlers(TryBlock<?> block, int target) {
        var result = new ArrayList<ImmutableExceptionHandler>();
        for (var h : block.getExceptionHandlers()) {
            if (EX.equals(h.getExceptionType())) result.add(new ImmutableExceptionHandler(EX, target));
            else if (h.getExceptionType()==null) result.add(ImmutableExceptionHandler.of(h));
            else throw new AssertionError(h);
        }
        if (result.isEmpty() || !EX.equals(result.get(0).getExceptionType())) throw new AssertionError(block);
        return result;
    }

    static Method patch(Method m, List<Site> sites) {
        var code = m.getImplementation();
        var ins = new ArrayList<Instruction>();
        var at = new HashMap<Integer,Instruction>();
        int end = 0;
        for (var op : code.getInstructions()) {
            at.put(end,op);
            ins.add(op);
            end += op.getCodeUnits();
        }
        var tries = new ArrayList<ImmutableTryBlock>();
        int count = 0, quickHandler = -1;
        for (var block : code.getTryBlocks()) {
            int cursor = block.getStartCodeAddress(), limit = cursor + block.getCodeUnitCount();
            for (var s : sites) {
                if (s.pc < cursor || s.pc >= limit) continue;
                var call = (Instruction35c)at.get(s.pc);
                boolean forced = call.getRegisterCount()==4;
                if (call.getOpcode()!=INVOKE_INTERFACE || call.getCodeUnits()!=3 ||
                    !call.getReference().toString().equals(forced ? FORCE : SET) ||
                    !at.containsKey(s.frozen) || !at.containsKey(s.clear) || !at.containsKey(s.unknown))
                    throw new AssertionError(m);
                if (cursor < s.pc) tries.add(new ImmutableTryBlock(cursor,s.pc-cursor,block.getExceptionHandlers()));
                int scratch = forced ? call.getRegisterF() : call.getRegisterG();
                int handler = end;
                if (s.quick) {
                    // 两种快速解冻用相同的寄存器和出口，共用一次回读逻辑。
                    if (scratch!=0 || call.getRegisterC()!=7 || call.getRegisterD()!=8 || call.getRegisterE()!=9)
                        throw new AssertionError(call);
                    if (quickHandler < 0) quickHandler = end;
                    handler = quickHandler;
                }
                tries.add(new ImmutableTryBlock(s.pc,3,handlers(block,handler)));
                cursor = s.pc+3;
                count++;
                if (handler!=end) continue;
                // reason 寄存器在两个出口都不再使用。复用调用现场的服务、PID 和 UID，
                // 不重新解析进程或再次调用 set。保留原 catchall 以释放持有的锁。
                int start = end;
                ins.add(new ImmutableInstruction11x(MOVE_EXCEPTION,scratch));
                ins.add(new ImmutableInstruction21c(CONST_STRING,s.tag,new ImmutableStringReference("ActivityManager")));
                ins.add(new ImmutableInstruction35c(INVOKE_STATIC,2,s.tag,scratch,0,0,0,WARN));
                ins.add(new ImmutableInstruction35c(INVOKE_INTERFACE,3,call.getRegisterC(),call.getRegisterD(),call.getRegisterE(),0,0,STATE));
                ins.add(new ImmutableInstruction11x(MOVE_RESULT,scratch));
                end += 10;
                if (!s.quick) {
                    ins.add(new ImmutableInstruction22b(AND_INT_LIT8,scratch,scratch,AOSP));
                    end += 2;
                }
                ins.add(new ImmutableInstruction21t(IF_NEZ,scratch,s.frozen-end));
                ins.add(new ImmutableInstruction20t(GOTO_16,s.clear-(end+2)));
                end += 4;
                tries.add(new ImmutableTryBlock(start,end-start,handlers(block,s.unknown)));
            }
            if (cursor < limit) tries.add(new ImmutableTryBlock(cursor,limit-cursor,block.getExceptionHandlers()));
        }
        if (count!=sites.size()) throw new AssertionError(m);
        tries.sort(Comparator.comparingInt(ImmutableTryBlock::getStartCodeAddress));
        var body = new ImmutableMethodImplementation(code.getRegisterCount(),ins,tries,code.getDebugItems());
        return new ImmutableMethod(m.getDefiningClass(),m.getName(),m.getParameters(),m.getReturnType(),
            m.getAccessFlags(),m.getAnnotations(),m.getHiddenApiRestrictions(),body);
    }

    public static void main(String[] args) throws Exception {
        var ops = Opcodes.forDexVersion(39);
        var source = DexFileFactory.loadDexFile(args[0],ops);
        var pool = new DexPool(ops);
        var expected = new HashMap<String,ClassDef>();
        for (var row : source.getClasses()) {
            ClassDef c = ImmutableClassDef.of(row);
            if (c.getType().equals(OPT) || c.getType().equals(AM+"CachedAppOptimizer$FreezeHandler;")) {
                var methods = new ArrayList<Method>();
                for (var m : c.getMethods()) {
                    var sites = TARGETS.get(m.toString());
                    methods.add(sites == null ? m : patch(m,sites));
                }
                c = new ImmutableClassDef(c.getType(),c.getAccessFlags(),c.getSuperclass(),c.getInterfaces(),
                    c.getSourceFile(),c.getAnnotations(),c.getFields(),methods);
            }
            expected.put(c.getType(),c);
            pool.internClass(c);
        }
        var out = new FileDataStore(new java.io.File(args[1]));
        try {pool.writeTo(out);} finally {out.close();}
        var dex = DexFileFactory.loadDexFile(args[1],ops);
        int count = CheckOutgoing.verify(dex);
        if (count!=CheckOutgoing.verify(source) || expected.size()!=6451 ||
            !source.getMethodSection().equals(dex.getMethodSection())) throw new AssertionError(count);
        var pending = new HashSet<>(TARGETS.keySet());
        var cp = new ClassPath(new DexClassProvider(dex));
        for (var row : dex.getClasses()) {
            var c = ImmutableClassDef.of(row);
            var want = expected.remove(c.getType());
            if (want==null || !RadioPatch.policies(want).equals(RadioPatch.policies(c)) ||
                !RadioPatch.render(want).equals(RadioPatch.render(c))) throw new AssertionError(c);
            for (var m : c.getMethods()) if (pending.remove(m.toString())) {
                var error = new MethodAnalyzer(cp,m,null,false).getAnalysisException();
                if (error!=null) throw error;
            }
        }
        if (!expected.isEmpty() || !pending.isEmpty()) throw new AssertionError(pending);
        System.out.println("冻结异常恢复回读 6451 个类，核对 "+count+" 个代码项，分析 3 个方法");
    }
}
