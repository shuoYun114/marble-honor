import com.android.tools.smali.dexlib2.*;
import com.android.tools.smali.dexlib2.builder.*;
import com.android.tools.smali.dexlib2.builder.instruction.*;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.iface.instruction.ReferenceInstruction;
import com.android.tools.smali.dexlib2.immutable.*;
import com.android.tools.smali.dexlib2.immutable.reference.ImmutableMethodReference;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import com.android.tools.smali.smali.Smali;
import com.android.tools.smali.smali.SmaliOptions;
import java.io.File;
import java.util.*;
import static com.android.tools.smali.dexlib2.Opcode.*;

class Toggle {
    static int at(MutableMethodImplementation body, int pc, Opcode opcode) {
        for (var inst : body.getInstructions()) {
            if (inst.getLocation().getCodeAddress() != pc) continue;
            if (inst.getOpcode() != opcode) throw new AssertionError(inst.getOpcode());
            return inst.getLocation().getIndex();
        }
        throw new AssertionError(pc);
    }

    static MethodImplementation patch(Method m, Method apply) {
        if (m.equals(apply)) return apply.getImplementation();
        if (!Set.of("<init>", "updateUseFreezer", "enableFreezer", "lambda$enableFreezer$0").contains(m.getName())) return null;
        var code = new MutableMethodImplementation(m.getImplementation());
        switch (m.getName()) {
            case "<init>": {
                if (m.getParameters().size() != 3) return null;
                // The constructor starts with one pause. Honor it even if a dump starts before boot finishes.
                int i = at(code, 0x8e, IPUT_BOOLEAN);
                var dest = ((ReferenceInstruction)code.getInstructions().get(i)).getReference();
                code.replaceInstruction(i, new BuilderInstruction22c(IPUT_BOOLEAN, 3, 6, dest));
                break;
            }
            case "updateUseFreezer": {
                // Keep factory, DeviceConfig and kernel checks. Post v0 without publishing it here.
                code.replaceInstruction(at(code, 0x5a, IGET_BOOLEAN), new BuilderInstruction10x(NOP));
                code.replaceInstruction(at(code, 0x52, IPUT_BOOLEAN), new BuilderInstruction10x(NOP));
                for (int pc : new int[]{0x49, 0x31}) {
                    code.replaceInstruction(at(code, pc, IPUT_BOOLEAN), new BuilderInstruction11n(CONST_4, 0, 0));
                }
                break;
            }
            case "enableFreezer": {
                // Off reserves a pause. Accept dump pauses and matching resumes while off, but never
                // release the reserved pause. Insert inside the existing monitor's protected range.
                var count = ((ReferenceInstruction)code.getInstructions().get(at(code, 10, IGET))).getReference();
                // A failed first pause cannot be balanced by a caller that never got a result.
                // Undo it under both locks before the original process-lock cleanup. A failed
                // resume (count == 0) must not consume an extra pause.
                var override = ((ReferenceInstruction)code.getInstructions().get(at(code, 0x47, IPUT_BOOLEAN))).getReference();
                int exit = at(code, 0x7b, MONITOR_EXIT);
                var unlock = code.newLabelForIndex(exit);
                code.addInstruction(exit, new BuilderInstruction22c(IGET, 0, 6, count));
                code.addInstruction(exit+1, new BuilderInstruction22t(IF_NE, 0, 3, unlock));
                code.addInstruction(exit+2, new BuilderInstruction11n(CONST_4, 0, 0));
                code.addInstruction(exit+3, new BuilderInstruction22c(IPUT, 0, 6, count));
                code.addInstruction(exit+4, new BuilderInstruction22c(IPUT_BOOLEAN, 0, 6, override));
                code.addInstruction(exit+5, new BuilderInstruction10t(GOTO, unlock));
                code.addInstruction(exit+6, new BuilderInstruction11x(MOVE_EXCEPTION, 7));
                var releaseOnFailure = code.newLabelForIndex(exit+6);
                code.addCatch(code.newLabelForIndex(exit), releaseOnFailure, releaseOnFailure);
                int i = at(code, 5, CONST_4);
                var guard = code.newLabelForIndex(i);
                code.addInstruction(i, new BuilderInstruction11n(CONST_4, 1, 1));
                var accept = code.newLabelForIndex(i);
                code.addInstruction(i, new BuilderInstruction22t(IF_LE, 4, 3, guard));
                code.addInstruction(i, new BuilderInstruction11n(CONST_4, 3, 1));
                code.addInstruction(i, new BuilderInstruction22c(IGET, 4, 6, count));
                code.addInstruction(i, new BuilderInstruction21t(IF_EQZ, 7, accept));
                code.addInstruction(i, new BuilderInstruction21t(IF_NEZ, 1, guard));
                break;
            }
            case "lambda$enableFreezer$0": {
                // Cancel queued freezes via the existing unfreeze path and recheck OOM policy on resume.
                var cancel = code.newLabelForIndex(at(code, 0x22, CONST_16));
                int i = at(code, 0x1c, INVOKE_VIRTUAL);
                var pending = new ImmutableMethodReference("Lcom/android/server/am/ProcessCachedOptimizerRecord;",
                    "isPendingFreeze", List.of(), "Z");
                code.addInstruction(i, new BuilderInstruction21t(IF_NEZ, 1, cancel));
                code.addInstruction(i, new BuilderInstruction11x(MOVE_RESULT, 1));
                code.addInstruction(i, new BuilderInstruction35c(INVOKE_VIRTUAL, 1, 0, 0, 0, 0, 0, pending));
                break;
            }
            default: return null;
        }
        return code;
    }

    static final String AMS = "Lcom/android/server/am/ActivityManagerService;";

    // Keep lookup and enforceDebuggable under the process lock. Use the checked thread
    // reference after leaving that lock, so no process lock is held while pausing.
    static MethodImplementation dump(Method method) {
        if (!method.getName().equals("dumpHeap") && !method.getName().equals("lambda$dumpHeap$28")) return null;
        var body = new MutableMethodImplementation(method.getImplementation());
        if (method.getName().equals("lambda$dumpHeap$28")) {
            // Resume even if sending the completion notification throws.
            var send = body.newLabelForIndex(at(body, 0, INVOKE_VIRTUAL));
            var end = body.newLabelForIndex(at(body, 3, IGET_OBJECT));
            var cleanup = List.copyOf(body.getInstructions().subList(1, 4));
            body.addInstruction(new BuilderInstruction11x(MOVE_EXCEPTION, 2));
            var fail = body.newLabelForIndex(body.getInstructions().size()-1);
            for (var inst : cleanup) {
                if (inst.getOpcode() == IGET_OBJECT) {
                    body.addInstruction(new BuilderInstruction22c(IGET_OBJECT, 0, 0, ((ReferenceInstruction)inst).getReference()));
                } else if (inst.getOpcode() == CONST_4) {
                    body.addInstruction(new BuilderInstruction11n(CONST_4, 1, 1));
                } else if (inst.getOpcode() == INVOKE_VIRTUAL) {
                    body.addInstruction(new BuilderInstruction35c(INVOKE_VIRTUAL, 2, 0, 1, 0, 0, 0,
                        ((ReferenceInstruction)inst).getReference()));
                } else throw new AssertionError(inst);
            }
            body.addInstruction(new BuilderInstruction11x(THROW, 2));
            body.addCatch(send, end, fail);
            return body;
        }
        var optimizer = (ReferenceInstruction)body.getInstructions().get(at(body, 0x29, IGET_OBJECT));
        var pause = (ReferenceInstruction)body.getInstructions().get(at(body, 0x2c, INVOKE_VIRTUAL));
        var dispatch = (ReferenceInstruction)body.getInstructions().get(at(body, 0x45, INVOKE_INTERFACE_RANGE));
        var success = body.newLabelForIndex(at(body, 0x4f, CONST_4));
        var unavailable = body.newLabelForIndex(at(body, 0x59, NEW_INSTANCE));
        var remote = body.newLabelForIndex(at(body, 0x8f, NEW_INSTANCE));
        var close = body.newLabelForIndex(at(body, 0x97, IF_EQZ));
        // v0 is dead on the successful lookup path. v2..v9 retain the original dispatch arguments.
        int i = at(body, 0x4f, CONST_4);
        // The original code reused v10 as the null Handler. Restore the descriptor for cleanup.
        body.addInstruction(i, new BuilderInstruction22x(MOVE_OBJECT_FROM16, 10, 18));
        body.addInstruction(i+1, new BuilderInstruction11n(CONST_4, 12, 0));
        body.addInstruction(i+2, new BuilderInstruction35c(INVOKE_VIRTUAL, 2, 0, 12, 0, 0, 0, pause.getReference()));
        body.addInstruction(i+3, new BuilderInstruction3rc(INVOKE_INTERFACE_RANGE, 2, 8, dispatch.getReference()));
        var begin = body.newLabelForIndex(i+1);
        var call = body.newLabelForIndex(i+3);
        body.addInstruction(new BuilderInstruction11x(MOVE_EXCEPTION, 11));
        var fail = body.newLabelForIndex(body.getInstructions().size()-1);
        body.addInstruction(new BuilderInstruction11n(CONST_4, 12, 1));
        body.addInstruction(new BuilderInstruction35c(INVOKE_VIRTUAL, 2, 0, 12, 0, 0, 0, pause.getReference()));
        int rethrow = body.getInstructions().size();
        body.addInstruction(new BuilderInstruction11x(THROW, 11));
        var propagate = body.newLabelForIndex(rethrow);

        // A failed pause owns no callback. A failed IPC returns one pause, then follows
        // the original RemoteException conversion or general failure cleanup.
        body.addInstruction(new BuilderInstruction11x(MOVE_EXCEPTION, 11));
        var abort = body.newLabelForIndex(rethrow+1);
        body.addInstruction(new BuilderInstruction10t(GOTO, close));
        body.addCatch(begin, call, abort);
        body.addCatch(call, success, fail);
        body.addCatch("Landroid/os/RemoteException;", propagate, abort, remote);
        body.addCatch(propagate, abort, abort);
        body.replaceInstruction(at(body, 0x45, INVOKE_INTERFACE_RANGE), new BuilderInstruction10x(NOP));
        body.replaceInstruction(at(body, 0x2c, INVOKE_VIRTUAL), new BuilderInstruction10x(NOP));
        body.replaceInstruction(at(body, 0x2b, CONST_4), new BuilderInstruction10x(NOP));
        // The native wrapper has an empty dumpHeap implementation and never calls back.
        // Treat it like an unavailable thread after the existing permission and process checks.
        int checked = at(body, 0x29, IGET_OBJECT);
        body.replaceInstruction(checked, new BuilderInstruction22c(IGET_OBJECT, 0, 10, optimizer.getReference()));
        body.addInstruction(checked, new BuilderInstruction21t(IF_NEZ, 12, unavailable));
        body.addInstruction(checked, new BuilderInstruction22c(INSTANCE_OF, 12, 2,
            new com.android.tools.smali.dexlib2.immutable.reference.ImmutableTypeReference(
                "Lcom/android/server/am/NativeApplicationThreadWrapper;")));
        return body;
    }

    static ClassDef patched(ClassDef cls, Method apply) {
        boolean ams = cls.getType().equals(AMS);
        var methods = new ArrayList<Method>();
        var changed = new HashSet<String>();
        for (var m : cls.getMethods()) {
            var body = ams ? dump(m) : patch(m, apply);
            if (body == null) methods.add(m);
            else {
                if (!changed.add(m.getName())) throw new AssertionError(m.getName());
                methods.add(new ImmutableMethod(m.getDefiningClass(), m.getName(), m.getParameters(),
                    m.getReturnType(), m.getAccessFlags(), m.getAnnotations(), m.getHiddenApiRestrictions(), body));
            }
        }
        if (changed.size() != (ams ? 2 : 5)) throw new AssertionError(changed);
        return new ImmutableClassDef(cls.getType(), cls.getAccessFlags(), cls.getSuperclass(),
            cls.getInterfaces(), cls.getSourceFile(), cls.getAnnotations(), cls.getFields(), methods);
    }

    public static void main(String[] args) throws Exception {
        var options = new SmaliOptions();
        options.apiLevel = 28;
        options.jobs = 1;
        options.outputDexFile = args[1];
        if (!Smali.assemble(options, args[0])) throw new AssertionError("冻结切换汇编失败");
        var ops = Opcodes.forDexVersion(39);
        var apply = DexFileFactory.loadDexFile(args[1], ops).getClasses().iterator().next().getMethods().iterator().next();
        var source = DexFileFactory.loadDexFile(args[2], ops);
        var pool = new DexPool(ops);
        var expected = new HashMap<String, ClassDef>();
        for (ClassDef cls : source.getClasses()) {
            if (cls.getType().equals(apply.getDefiningClass()) || cls.getType().equals(AMS)) cls = patched(cls, apply);
            if (cls.getType().equals("Lcom/android/server/policy/EasyWakeUpManager;")) throw new AssertionError("DEX 分区变化");
            expected.put(cls.getType(), cls);
            pool.internClass(cls);
        }
        int count = expected.size();
        if (!expected.containsKey(apply.getDefiningClass())) throw new AssertionError(apply);
        var file = new FileDataStore(new File(args[3]));
        try { pool.writeTo(file); } finally { file.close(); }
        for (ClassDef cls : DexFileFactory.loadDexFile(args[3], ops).getClasses()) {
            var want = expected.remove(cls.getType());
            if (want == null || (!CheckTouch.render(want).equals(CheckTouch.render(cls)) &&
                    !CheckTouch.render(CheckTouch.withDefaults(want)).equals(CheckTouch.render(CheckTouch.withDefaults(cls))))) {
                throw new AssertionError(cls.getType());
            }
        }
        if (!expected.isEmpty()) throw new AssertionError(expected.keySet());
        System.out.println("冻结切换回读核对 " + count + " 个类");
    }
}
