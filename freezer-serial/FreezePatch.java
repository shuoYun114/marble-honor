import java.util.*;
import com.android.tools.smali.dexlib2.*;
import com.android.tools.smali.dexlib2.analysis.*;
import com.android.tools.smali.dexlib2.builder.*;
import com.android.tools.smali.dexlib2.builder.instruction.*;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.iface.instruction.ReferenceInstruction;
import com.android.tools.smali.dexlib2.immutable.*;
import com.android.tools.smali.dexlib2.immutable.reference.*;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import static com.android.tools.smali.dexlib2.Opcode.*;

// 同一 ProcessRecord 重新排期时，队列移除操作碰不到已经出队、正在等锁的旧消息。
class FreezePatch {
    static final String AM = "Lcom/android/server/am/";
    static final String OPT = AM + "CachedAppOptimizer;";
    static final String HANDLER = AM + "CachedAppOptimizer$FreezeHandler;";
    static final String RECORD = AM + "ProcessCachedOptimizerRecord;";
    static final String PROC = AM + "ProcessRecord;";
    static final String PREVIOUS = HANDLER + "->freezeProcess(" + PROC + ")V";
    static final ImmutableMethodReference FREEZE = new ImmutableMethodReference(HANDLER, "freezeProcess", List.of(PROC,"I"), "Z");
    // 该 services.dex 不含 hiddenapi 表，沿用同包字段可见性，不向已有成员追加策略。
    static final ImmutableField SERIAL = new ImmutableField(RECORD, "marbleFreezeSerial", "I",
        AccessFlags.VOLATILE.getValue(), null, Set.of(), Set.of());
    static final ImmutableFieldReference ARG = new ImmutableFieldReference("Landroid/os/Message;", "arg2", "I");
    static final Map<String,Set<String>> EDITS = Map.of(OPT, Set.of("freezeAppAsyncInternalLSP"),
        HANDLER, Set.of("handleMessage", "freezeProcess"), RECORD, Set.of());

    static int at(MutableMethodImplementation b, int pc, Opcode expected) {
        for (var op : b.getInstructions()) if (op.getLocation().getCodeAddress() == pc) {
            if (op.getOpcode() != expected) throw new AssertionError(op.getOpcode());
            return op.getLocation().getIndex();
        }
        throw new AssertionError(pc);
    }

    static void insert(MutableMethodImplementation b, int i, BuilderInstruction... ops) {
        for (var op : ops) b.addInstruction(i++, op);
    }

    static Method replace(Method m, MethodImplementation b) {
        return new ImmutableMethod(m.getDefiningClass(), m.getName(), m.getParameters(), m.getReturnType(),
            m.getAccessFlags(), m.getAnnotations(), m.getHiddenApiRestrictions(), b);
    }

    // 两处都在原进程锁下。保留 what=3、arg1=1 和 obj，arg2 原先恒为零。
    static void tag(MutableMethodImplementation b, int pc) {
        int i = at(b, pc, INVOKE_VIRTUAL);
        var op = (BuilderInstruction35c)b.getInstructions().get(i);
        if (!op.getReference().toString().equals("Landroid/os/Handler;->obtainMessage(IIILjava/lang/Object;)Landroid/os/Message;") ||
            op.getRegisterF()!=2 || op.getRegisterG()!=9) throw new AssertionError(pc);
        insert(b, i, new BuilderInstruction22c(IGET,2,0,SERIAL),
            new BuilderInstruction22b(ADD_INT_LIT8,2,2,1), new BuilderInstruction22c(IPUT,2,0,SERIAL));
    }

    static Method schedule(Method m) {
        var b = new MutableMethodImplementation(m.getImplementation());
        var pending = ((ReferenceInstruction)b.getInstructions().get(at(b,0x99,INVOKE_VIRTUAL))).getReference();
        var report = ((ReferenceInstruction)b.getInstructions().get(at(b,0x88,INVOKE_DIRECT))).getReference();
        var record = ((ReferenceInstruction)b.getInstructions().get(at(b,0x1f,IGET_OBJECT))).getReference();
        if (b.getRegisterCount()!=13 || !pending.toString().equals(RECORD+"->setPendingFreeze(Z)V") ||
            !report.toString().equals(OPT+"->reportProcessFreezableChangedLocked("+PROC+")V")) throw new AssertionError(m);
        // 排期者可能只持进程锁。零延迟消息在 send 返回前就能到达 AMS 初检。
        // 发送前发布 pending，成功后不能再写一次，避免覆盖已消费的状态。
        var done = b.newLabelForIndex(at(b,0xbd,RETURN_VOID));
        var success = b.newLabelForIndex(at(b,0x9c,SGET_BOOLEAN));
        int i = at(b,0x99,INVOKE_VIRTUAL);
        b.addInstruction(i+1,new BuilderInstruction10t(GOTO,done));
        b.addInstruction(i,new BuilderInstruction11x(MOVE_RESULT,3));
        b.addInstruction(i+1,new BuilderInstruction21t(IF_NEZ,3,success));
        var delayed = b.newLabelForIndex(at(b,0x96,INVOKE_VIRTUAL));
        b.addInstruction(at(b,0x96,INVOKE_VIRTUAL),new BuilderInstruction35c(INVOKE_VIRTUAL,2,0,3,0,0,0,pending));
        tag(b,0x92);
        // 加急替换分支原本只移除旧消息。入队失败则清除旧标记并通知广播队列。
        var immediateDone = b.newLabelForIndex(at(b,0x3e,RETURN_VOID));
        i = at(b,0x3b,INVOKE_VIRTUAL);
        var send = ((ReferenceInstruction)b.getInstructions().get(i)).getReference();
        if (!send.toString().equals("Landroid/os/Handler;->sendMessage(Landroid/os/Message;)Z")) throw new AssertionError(send);
        b.replaceInstruction(i,new BuilderInstruction35c(INVOKE_VIRTUAL,2,8,12,0,0,0,send));
        b.replaceInstruction(i-1,new BuilderInstruction11x(MOVE_RESULT_OBJECT,12));
        insert(b,i+1,new BuilderInstruction11x(MOVE_RESULT,3), new BuilderInstruction21t(IF_NEZ,3,immediateDone),
            new BuilderInstruction35c(INVOKE_VIRTUAL,2,0,3,0,0,0,pending),
            new BuilderInstruction35c(INVOKE_DIRECT,2,7,9,0,0,0,report));
        var immediate = b.newLabelForIndex(i);
        tag(b,0x37);
        insert(b,at(b,0x35,IGET_OBJECT),new BuilderInstruction12x(MOVE_OBJECT,7,8),
            new BuilderInstruction22c(IGET_OBJECT,0,9,record));
        // 两条发送路径都由 v0 持有本进程记录。仅保护发送本身，异常按原样传播。
        int end = b.getInstructions().size();
        b.addInstruction(new BuilderInstruction11x(MOVE_EXCEPTION,1));
        b.addInstruction(new BuilderInstruction11n(CONST_4,3,0));
        b.addInstruction(new BuilderInstruction35c(INVOKE_VIRTUAL,2,0,3,0,0,0,pending));
        b.addInstruction(new BuilderInstruction11x(THROW,1));
        var fail = b.newLabelForIndex(end);
        for (var start : List.of(delayed,immediate)) {
            int idx = start.getLocation().getIndex();
            if (b.getInstructions().get(idx).getOpcode()!=INVOKE_VIRTUAL ||
                b.getInstructions().get(idx+1).getOpcode()!=MOVE_RESULT) throw new AssertionError(m);
            b.addCatch(start,b.newLabelForIndex(idx+1),fail);
        }
        return replace(m,b);
    }

    static Method dispatch(Method m) {
        var b = new MutableMethodImplementation(m.getImplementation());
        int i = at(b,0xfa,INVOKE_DIRECT);
        if (b.getRegisterCount()!=12 || !((ReferenceInstruction)b.getInstructions().get(i)).getReference().toString().equals(PREVIOUS))
            throw new AssertionError(m);
        var unlock = b.newLabelForIndex(at(b,0xd9,MONITOR_EXIT));
        // v5 保存出队消息的序号。第二次核对不通过时复用原释放 AMS 锁的出口，避免误报取消。
        b.replaceInstruction(i, new BuilderInstruction35c(INVOKE_DIRECT,3,4,10,5,0,0,FREEZE));
        insert(b,i+1,new BuilderInstruction11x(MOVE_RESULT,0),new BuilderInstruction21t(IF_EQZ,0,unlock));
        insert(b,at(b,0xd3,INVOKE_VIRTUAL),new BuilderInstruction22c(IGET,3,0,SERIAL),
            new BuilderInstruction22t(IF_NE,3,5,unlock));
        insert(b,at(b,0xc1,IGET_OBJECT),new BuilderInstruction22c(IGET,5,11,ARG));
        return replace(m,b);
    }

    // 仅本机荣耀实现的明确失败码 8 及服务缺失走取消。0 为实际冻结，1 为已有冻结来源。
    static void checkController(MutableMethodImplementation b) {
        var ins = b.getInstructions();
        var cancel = b.newLabelForIndex(at(b,0xba,IGET_OBJECT));
        var warn = b.newLabelForIndex(at(b,0x19c,CONST_STRING));
        var ok = b.newLabelForIndex(at(b,0x170,INVOKE_STATIC));
        var owner = ((ReferenceInstruction)ins.get(at(b,0xff,IGET_OBJECT))).getReference();
        var get = ((ReferenceInstruction)ins.get(at(b,0x101,INVOKE_STATIC))).getReference();
        var release = ((ReferenceInstruction)ins.get(at(b,0x111,INVOKE_VIRTUAL))).getReference();
        int call = at(b,0x16d,INVOKE_INTERFACE);
        if (!((ReferenceInstruction)ins.get(call)).getReference().toString().contains("->setProcessFrozen(IIZ") ||
            !release.toString().equals(AM+"Freezer;->freezeBinder(IZI)I")) throw new AssertionError(release);
        // 当前方法原有 Exception 处理仍覆盖新增的撤回调用。v1 和 v2 是处理器及进程，
        // v10 保持 0，v12 是本次 pid。失败走已有的广播状态刷新及退出进程锁路径。
        insert(b,call+1,new BuilderInstruction11x(MOVE_RESULT,6),new BuilderInstruction21s(CONST_16,7,8),
            new BuilderInstruction22t(IF_NE,6,7,ok),new BuilderInstruction21t(IF_EQZ,15,cancel),
            new BuilderInstruction22c(IGET_OBJECT,6,1,owner),
            new BuilderInstruction35c(INVOKE_STATIC,1,6,0,0,0,0,get),new BuilderInstruction11x(MOVE_RESULT_OBJECT,6),
            new BuilderInstruction35c(INVOKE_VIRTUAL,4,6,12,10,10,0,release),new BuilderInstruction11x(MOVE_RESULT,6),
            new BuilderInstruction21t(IF_NEZ,6,warn),new BuilderInstruction20t(GOTO_16,cancel));
        var failed = b.newLabelForIndex(call+4);
        b.replaceInstruction(at(b,0x167,IF_EQZ),new BuilderInstruction21t(IF_EQZ,6,failed));
        // 仅本次已暂停 Binder 且没有立即移交 PG 时才需要撤回。跳过、忙或异常均不算成功。
        b.addInstruction(at(b,0x126,IF_EQZ),new BuilderInstruction22b(XOR_INT_LIT8,15,0,1));
        b.addInstruction(at(b,0xeb,IGET_OBJECT),new BuilderInstruction11n(CONST_4,15,0));
    }

    static Method consume(Method m) {
        var b = new MutableMethodImplementation(m.getImplementation());
        if (!m.toString().equals(PREVIOUS) || b.getRegisterCount()!=19 || m.getAccessFlags()!=2)
            throw new AssertionError(m);
        // 保留原参数 v17、v18。仅新增 v19，进入原进程锁后核对，直到清标记期间不释放锁。
        int[] exits = {0x2f2,0x2c8,0x293,0x121,0xc6,0xac,0x7a,0x31};
        var returns = new ArrayList<MethodLocation>();
        for (int pc : exits) returns.add(b.getInstructions().get(at(b,pc,RETURN_VOID)).getLocation());
        checkController(b);
        for (var exit : returns) {
            int i = exit.getIndex();
            if (exit==returns.get(returns.size()-1)) {
                // 同序号被正常取消时仍走厂商取消通知。只有已被新消息替换的旧任务静默退出。
                b.replaceInstruction(i,new BuilderInstruction11x(RETURN,14));
            } else {
                b.replaceInstruction(i,new BuilderInstruction11n(CONST_4,0,1));
                b.addInstruction(i+1,new BuilderInstruction11x(RETURN,0));
            }
        }
        var unlock = b.newLabelForIndex(at(b,0x2a,MONITOR_EXIT));
        insert(b,at(b,0x24,INVOKE_VIRTUAL),new BuilderInstruction22x(MOVE_FROM16,13,19),
            new BuilderInstruction22c(IGET,10,8,SERIAL),new BuilderInstruction11n(CONST_4,14,0),
            new BuilderInstruction22t(IF_NE,10,13,unlock),new BuilderInstruction11n(CONST_4,14,1));
        var params = new ArrayList<MethodParameter>(m.getParameters());
        params.add(new ImmutableMethodParameter("I",Set.of(),null));
        return new ImmutableMethod(HANDLER,m.getName(),params,"Z",m.getAccessFlags(),m.getAnnotations(),
            m.getHiddenApiRestrictions(),new ImmutableMethodImplementation(20,b.getInstructions(),b.getTryBlocks(),b.getDebugItems()));
    }

    static ClassDef edit(ImmutableClassDef c) {
        var fields = new ArrayList<Field>();
        for (var f : c.getFields()) {
            if (f.getName().equals(SERIAL.getName())) throw new AssertionError(f);
            fields.add(f);
        }
        if (c.getType().equals(RECORD)) fields.add(SERIAL);
        var methods = new ArrayList<Method>();
        var targets = new HashSet<>(EDITS.get(c.getType()));
        for (var m : c.getMethods()) {
            if (!targets.remove(m.getName())) methods.add(m);
            else if (m.getName().equals("handleMessage")) methods.add(dispatch(m));
            else if (m.getName().equals("freezeProcess")) methods.add(consume(m));
            else methods.add(schedule(m));
        }
        if (!targets.isEmpty()) throw new AssertionError(targets);
        return new ImmutableClassDef(c.getType(),c.getAccessFlags(),c.getSuperclass(),c.getInterfaces(),
            c.getSourceFile(),c.getAnnotations(),fields,methods);
    }

    public static void main(String[] args) throws Exception {
        var ops = Opcodes.forDexVersion(39);
        var expected = new HashMap<String,ClassDef>();
        var pool = new DexPool(ops);
        var source = DexFileFactory.loadDexFile(args[0],ops);
        for (var row : source.getClasses()) {
            var original = ImmutableClassDef.of(row);
            ClassDef c = EDITS.containsKey(row.getType()) ? edit(original) : original;
            expected.put(c.getType(),c);
            pool.internClass(c);
        }
        if (expected.size()!=6451 || !expected.keySet().containsAll(EDITS.keySet())) throw new AssertionError();
        var store = new FileDataStore(new java.io.File(args[1]));
        try {pool.writeTo(store);} finally {store.close();}
        var dex = DexFileFactory.loadDexFile(args[1],ops);
        int count = CheckOutgoing.verify(dex);
        if (count!=CheckOutgoing.verify(source)) throw new AssertionError(count);
        int calls=0;
        for (var ref : dex.getMethodSection()) {
            if (ref.toString().equals(PREVIOUS)) throw new AssertionError(ref);
            if (ref.equals(FREEZE)) calls++;
        }
        if (calls!=1) throw new AssertionError();
        var cp = new ClassPath(new DexClassProvider(dex));
        int changed=0;
        for (var row : dex.getClasses()) {
            var c = ImmutableClassDef.of(row);
            var want=expected.remove(c.getType());
            if (want==null || !RadioPatch.policies(want).equals(RadioPatch.policies(c)) ||
                (!RadioPatch.render(want).equals(RadioPatch.render(c)) &&
                 !RadioPatch.render(CheckTouch.withDefaults(want)).equals(RadioPatch.render(CheckTouch.withDefaults(c)))))
                throw new AssertionError(c);
            for (var m : c.getMethods()) if (EDITS.getOrDefault(c.getType(),Set.of()).contains(m.getName())) {
                var error=new MethodAnalyzer(cp,m,null,false).getAnalysisException();
                if (error!=null) throw error;
                ++changed;
            }
        }
        if (!expected.isEmpty() || changed!=3) throw new AssertionError();
        System.out.println("冻结排期回读 6451 个类，核对 "+count+" 个方法的调用参数，分析 3 个方法");
    }
}
