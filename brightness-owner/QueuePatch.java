import com.android.tools.smali.dexlib2.*;
import com.android.tools.smali.dexlib2.analysis.*;
import com.android.tools.smali.dexlib2.builder.*;
import com.android.tools.smali.dexlib2.builder.instruction.*;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.iface.instruction.*;
import com.android.tools.smali.dexlib2.immutable.*;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import com.android.tools.smali.smali.Smali;
import com.android.tools.smali.smali.SmaliOptions;
import java.io.File;
import java.util.*;
import static com.android.tools.smali.dexlib2.Opcode.*;

// 仅替换 LightImpl 中相邻的赋值和消息调用，不扩大驱动、面板映射或设置写入的锁范围。
class QueuePatch {
    static final String PKG = "Lcom/android/server/lights/";
    static final String LIGHT = PKG + "LightsService$LightImpl;";
    static final String HELPER = PKG + "MarbleLightQueue;";
    static final Opcodes OPS = Opcodes.forDexVersion(39);
    static final Set<String> CHANGES = Set.of("hnMapIntoRealBacklightLevel", "hnMapIntoRealBacklightLevelSdr",
        "setBrightness", "updateUserId", "writeAutoBrightnessDbEnable");

    static int at(MutableMethodImplementation body, int pc, Opcode opcode, String target) {
        for (var inst : body.getInstructions()) {
            if (inst.getLocation().getCodeAddress() != pc) continue;
            if (inst.getOpcode() != opcode || (target != null && !((ReferenceInstruction)inst)
                    .getReference().toString().endsWith(target))) throw new AssertionError(inst.getOpcode());
            return inst.getLocation().getIndex();
        }
        throw new AssertionError(pc);
    }

    static boolean selected(Method m) {
        return CHANGES.contains(m.getName()) && (!m.getName().equals("setBrightness") || m.getParameters().size() == 2);
    }

    static Method edit(Method m, Map<String,Method> helpers) {
        var body = new MutableMethodImplementation(m.getImplementation());
        switch (m.getName()) {
            case "updateUserId": {
                int i = at(body, 2, INVOKE_VIRTUAL, "->updateCurrentUserId(I)V");
                body.replaceInstruction(i, new BuilderInstruction35c(INVOKE_STATIC, 2, 0, 1, 0, 0, 0, helpers.get("switchUser")));
                break;
            }
            case "writeAutoBrightnessDbEnable": {
                int i = at(body, 2, IPUT_BOOLEAN, "->mWriteAutoBrightnessDbEnable:Z");
                if (at(body, 4, IF_EQZ, null) != i+1 || at(body, 6, INVOKE_VIRTUAL,
                        "->sendUpdateaAutoBrightnessDbMsg()V") != i+2) throw new AssertionError();
                body.replaceInstruction(i, new BuilderInstruction35c(INVOKE_STATIC, 2, 0, 1, 0, 0, 0, helpers.get("enable")));
                body.removeInstruction(i+2);
                body.removeInstruction(i+1);
                break;
            }
            default: {
                int pc = m.getName().equals("setBrightness") ? 0x80 : 0x19;
                int i = at(body, pc, IPUT, "->mLcdBrightness:F");
                if (at(body, pc+2, INVOKE_VIRTUAL, "->sendUpdateaAutoBrightnessDbMsg(Z)V") != i+1)
                    throw new AssertionError(m);
                var put = (TwoRegisterInstruction)body.getInstructions().get(i);
                var send = (FiveRegisterInstruction)body.getInstructions().get(i+1);
                if (send.getRegisterC() != put.getRegisterB() || send.getRegisterCount() != 2) throw new AssertionError(m);
                var call = new BuilderInstruction35c(INVOKE_STATIC, 3, put.getRegisterB(), put.getRegisterA(),
                    send.getRegisterD(), 0, 0, helpers.get("submit"));
                body.replaceInstruction(i, call);
                body.removeInstruction(i+1);
            }
        }
        return new ImmutableMethod(LIGHT, m.getName(), m.getParameters(), m.getReturnType(), m.getAccessFlags(),
            m.getAnnotations(), m.getHiddenApiRestrictions(), body);
    }

    public static void main(String[] args) throws Exception {
        var options = new SmaliOptions();
        options.apiLevel = 28;
        options.jobs = 1;
        options.outputDexFile = args[1];
        if (!Smali.assemble(options, args[0])) throw new AssertionError("采样汇编失败");
        var patch = DexFileFactory.loadDexFile(args[1], OPS).getClasses();
        var helper = patch.iterator().next();
        if (patch.size() != 1 || !HELPER.equals(helper.getType())) throw new AssertionError();
        var methods = new HashMap<String,Method>();
        for (var m : helper.getMethods()) methods.put(m.getName(), m);
        if (!methods.keySet().equals(Set.of("submit", "enable", "switchUser"))) throw new AssertionError();
        var source = DexFileFactory.loadDexFile(args[2], OPS);
        var pool = new DexPool(OPS);
        var expected = new HashMap<String,ClassDef>();
        var changed = new HashSet<String>();
        for (ClassDef c : source.getClasses()) {
            if (c.getType().equals(LIGHT)) {
                var result = new ArrayList<Method>();
                for (var m : c.getMethods()) {
                    if (selected(m)) {
                        if (!changed.add(m.getName())) throw new AssertionError(m);
                        m = edit(m, methods);
                    }
                    result.add(m);
                }
                c = new ImmutableClassDef(c.getType(), c.getAccessFlags(), c.getSuperclass(), c.getInterfaces(),
                    c.getSourceFile(), c.getAnnotations(), c.getFields(), result);
            }
            if (c.getType().endsWith("/EasyWakeUpManager;")) throw new AssertionError("分区变化");
            expected.put(c.getType(), c);
            pool.internClass(c);
        }
        if (expected.size() != 6940 || expected.put(HELPER, helper) != null || !changed.equals(CHANGES))
            throw new AssertionError(changed);
        pool.internClass(helper);
        var store = new FileDataStore(new File(args[3]));
        try { pool.writeTo(store); } finally { store.close(); }
        var dex = DexFileFactory.loadDexFile(args[3], OPS);
        var path = new ClassPath(new DexClassProvider(dex));
        int checked = 0;
        for (var c : dex.getClasses()) {
            var want = expected.remove(c.getType());
            if (want == null || !CheckTouch.render(want).equals(CheckTouch.render(c))) throw new AssertionError(c.getType());
            if (!c.getType().equals(LIGHT) && !c.getType().equals(HELPER)) continue;
            for (var method : c.getMethods()) {
                if (c.getType().equals(LIGHT) && !selected(method)) continue;
                var analyzer = new MethodAnalyzer(path, method, null, false);
                if (analyzer.getAnalysisException() != null) throw analyzer.getAnalysisException();
                checked++;
            }
        }
        if (!expected.isEmpty() || checked != 8) throw new AssertionError(checked);
        System.out.println("上游亮度采样回读核对 6941 个类，分析 8 个方法");
    }
}
