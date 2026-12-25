import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.*;
import java.util.zip.Adler32;
import com.android.tools.smali.dexlib2.*;
import com.android.tools.smali.dexlib2.analysis.*;
import com.android.tools.smali.dexlib2.builder.MutableMethodImplementation;
import com.android.tools.smali.dexlib2.builder.instruction.*;
import com.android.tools.smali.dexlib2.dexbacked.DexBackedDexFile;
import com.android.tools.smali.dexlib2.dexbacked.raw.ItemType;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.immutable.*;
import com.android.tools.smali.dexlib2.util.MethodUtil;
import com.android.tools.smali.dexlib2.writer.io.MemoryDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import static com.android.tools.smali.dexlib2.Opcode.*;

// r61 扩展版：在 r60 17 个人脸入口基础上新增 10 个查询、失败计数、重置与命名入口（共 27 个）。
class FacePatch {
    static final String PKG = "Lhihonor/android/security/facerecognition/";
    static final String MANAGER = PKG + "FaceRecognizeManagerImpl;";
    static final String FACE = PKG + "MarbleFace;";
    static final String INFO = PKG + "FaceRecognizeManagerImpl$FaceInfo;";
    static final String ABILITY = PKG + "FaceRecognizeManagerImpl$FaceRecognitionAbility;";
    static final String CALLBACK = PKG + "FaceRecognizeManagerImpl$FaceRecognizeCallback;";
    static final String ARGS = "(Landroid/content/Context;" + CALLBACK + ")";
    static final String CTOR = "<init>" + ARGS + "V";
    static final String CREATE = "create" + ARGS + FACE;
    static final String SETTER = "setCallback(" + CALLBACK + ")V";
    static final Set<String> ENTRIES = Set.of(CTOR, SETTER,
        "init()I", "release()I", "preEnroll()J", "postEnroll()V",
        "enroll(II[BLandroid/view/Surface;)I", "cancelEnroll(I)I",
        "getEnrolledFaceIDs()[I", "getEnrolledFaceIDs(I)[I",
        "getFaceInfo(I)" + INFO, "getFaceInfo(II)" + INFO, "remove(II)I", "remove(III)I",
        "authenticate(JILandroid/view/Surface;)I", "cancelAuthenticate(J)I", "getLockoutMode()I",
        // r61 新增 10 个入口
        "getHardwareSupportType()I",
        "getFaceRecognitionAbility()" + ABILITY,
        "getAngleDim()I",
        "getTotalAuthFailedTimes()I",
        "resetTimeout()V",
        "getRemainingNum()I",
        "getRemainingTime()J",
        "rename(ILjava/lang/String;)I",
        "rename(IILjava/lang/String;)I",
        "setEnrollInfo([I)I");
    static final Set<HiddenApiRestriction> BLOCKED = Set.of(HiddenApiRestriction.BLACKLIST);
    static final Field FIELD = new ImmutableField(MANAGER, "mMarbleFace", FACE,
        AccessFlags.PRIVATE.getValue() | AccessFlags.FINAL.getValue(), null, Set.of(), BLOCKED);

    static String signature(Method m) {
        return m.getName() + "(" + String.join("", m.getParameterTypes()) + ")" + m.getReturnType();
    }

    static Method route(Method m, Method target) {
        String sig = signature(m);
        if (target == null || target.getImplementation() == null || AccessFlags.PRIVATE.isSet(target.getAccessFlags()) ||
            MethodUtil.isStatic(target) != sig.equals(CTOR))
            throw new IllegalArgumentException("缺少可调用的 MarbleFace." + (sig.equals(CTOR) ? CREATE : sig));
        // p0 之前至少有 v0。按寄存器字数计算参数区，J 占两字，不能按 Java 形参数计数。
        var body = new MutableMethodImplementation(m.getImplementation());
        int words = MethodUtil.getParameterRegisterCount(m);
        int self = body.getRegisterCount() - words;
        if (MethodUtil.isStatic(m) || self < 1 || self > 15) throw new AssertionError(m);
        if (sig.equals(CTOR)) {
            var code = body.getInstructions();
            int i = code.size() - 1;
            if (self != 2 || code.get(i).getOpcode() != RETURN_VOID ||
                code.stream().filter(op -> op.getOpcode() == RETURN_VOID).count() != 1)
                throw new AssertionError(m);
            body.addInstruction(i++, new BuilderInstruction35c(INVOKE_STATIC, 2, 3, 4, 0, 0, 0, target));
            body.addInstruction(i++, new BuilderInstruction11x(MOVE_RESULT_OBJECT, 0));
            body.addInstruction(i, new BuilderInstruction22c(IPUT_OBJECT, 0, self, FIELD));
        } else {
            // 标签、原分支和调试位置均跟随原指令移动。null 分支不改写任何参数。
            var original = body.newLabelForIndex(0);
            int i = 0;
            body.addInstruction(i++, new BuilderInstruction22c(IGET_OBJECT, 0, self, FIELD));
            body.addInstruction(i++, new BuilderInstruction21t(IF_EQZ, 0, original));
            if (sig.equals(SETTER)) {
                // 保留 p0，两个分支都要执行原有日志和 mCallback 写入。
                body.addInstruction(i, new BuilderInstruction35c(INVOKE_VIRTUAL, 2, 0, self+1, 0, 0, 0, target));
            } else {
                body.addInstruction(i++, new BuilderInstruction12x(MOVE_OBJECT, self, 0));
                body.addInstruction(i++, new BuilderInstruction3rc(INVOKE_VIRTUAL_RANGE, self, words, target));
                switch (m.getReturnType()) {
                    case "V" -> body.addInstruction(i, new BuilderInstruction10x(RETURN_VOID));
                    case "I", "J", "[I", INFO, ABILITY -> {
                        boolean wide = m.getReturnType().equals("J"), scalar = m.getReturnType().equals("I");
                        Opcode move = wide ? MOVE_RESULT_WIDE : scalar ? MOVE_RESULT : MOVE_RESULT_OBJECT;
                        Opcode ret = wide ? RETURN_WIDE : scalar ? RETURN : RETURN_OBJECT;
                        body.addInstruction(i++, new BuilderInstruction11x(move, 0));
                        body.addInstruction(i, new BuilderInstruction11x(ret, 0));
                    }
                    default -> throw new AssertionError(m);
                }
            }
        }
        return new ImmutableMethod(MANAGER, m.getName(), m.getParameters(), m.getReturnType(), m.getAccessFlags(),
            m.getAnnotations(), m.getHiddenApiRestrictions(), body);
    }

    static ClassDef manager(ClassDef old, ClassDef helper) {
        if (helper == null || AccessFlags.INTERFACE.isSet(helper.getAccessFlags()))
            throw new IllegalArgumentException("缺少 MarbleFace 类");
        var targets = new HashMap<String,Method>();
        for (var m : helper.getMethods()) targets.put(signature(m), m);
        var fields = new ArrayList<Field>();
        old.getFields().forEach(fields::add);
        fields.add(FIELD);
        var methods = new ArrayList<Method>();
        var remaining = new HashSet<>(ENTRIES);
        for (Method m : old.getMethods()) {
            String sig = signature(m);
            if (remaining.remove(sig)) m = route(m, targets.get(sig.equals(CTOR) ? CREATE : sig));
            methods.add(m);
        }
        if (!remaining.isEmpty()) throw new AssertionError(remaining);
        return new ImmutableClassDef(MANAGER, old.getAccessFlags(), old.getSuperclass(), old.getInterfaces(),
            old.getSourceFile(), old.getAnnotations(), fields, methods);
    }

    // 新增类及字段不向应用开放，保留 helper 自身的访问标志、代码及注解。
    static ClassDef helper(ClassDef c) {
        String type = c.getType();
        if (!FACE.equals(type) && !type.matches(PKG + "MarbleFace\\$[^/;]+;"))
            throw new IllegalArgumentException("helper 中有其他类 " + type);
        var fields = new ArrayList<Field>();
        for (var f : c.getFields()) fields.add(new ImmutableField(type, f.getName(), f.getType(),
            f.getAccessFlags(), f.getInitialValue(), f.getAnnotations(), BLOCKED));
        var methods = new ArrayList<Method>();
        for (var m : c.getMethods()) methods.add(new ImmutableMethod(type, m.getName(), m.getParameters(),
            m.getReturnType(), m.getAccessFlags(), m.getAnnotations(), BLOCKED, m.getImplementation()));
        return new ImmutableClassDef(type, c.getAccessFlags(), c.getSuperclass(), c.getInterfaces(),
            c.getSourceFile(), c.getAnnotations(), fields, methods);
    }

    static String key(Member m) {
        return m.getAccessFlags() + " " + m;
    }

    // r59 的 hiddenapi 项均为单字节。类偏移为零时整类策略默认为零，仍须核对每个成员。
    static Map<String,Integer> offsets(DexBackedDexFile dex) {
        var data = dex.getBuffer();
        int base = dex.getMapItemForSection(ItemType.HIDDENAPI_CLASS_DATA_ITEM).getOffset();
        int i = 0, pos = base + 4 + 4 * dex.getClassSection().size();
        var result = new HashMap<String,Integer>();
        for (var c : dex.getClassSection()) {
            int off = data.readSmallUint(base + 4 * ++i);
            if (off != 0 && off != pos - base) throw new AssertionError(c);
            var members = new ArrayList<Member>();
            c.getFields().forEach(members::add);
            c.getMethods().forEach(members::add);
            for (var m : members) {
                int p = off == 0 ? 0 : pos++;
                if ((p != 0 && data.readUbyte(p) >= 128) || result.put(key(m), p) != null)
                    throw new AssertionError(m);
            }
        }
        if (pos - base != data.readSmallUint(base)) throw new AssertionError("hiddenapi 长度不符");
        return result;
    }

    static Map<String,Integer> policies(DexBackedDexFile dex) {
        var result = offsets(dex);
        result.replaceAll((key, p) -> p == 0 ? 0 : dex.getBuffer().readUbyte(p));
        return result;
    }

    // 本地 dexlib2 未识别 0x20。只允许恢复该位，按完整描述符及访问标志而非旧索引匹配。
    static void restore(byte[] data, Opcodes ops, Map<String,Integer> expected) throws Exception {
        var positions = offsets(new DexBackedDexFile(ops, data));
        if (!expected.keySet().equals(positions.keySet())) throw new AssertionError("成员或访问标志变化");
        positions.forEach((key, p) -> {
            int flags = expected.get(key);
            if (p == 0 ? flags != 0 : data[p] != (flags & ~0x20)) throw new AssertionError(key);
            if (p != 0) data[p] = (byte)flags;
        });
        var sha = MessageDigest.getInstance("SHA-1");
        sha.update(data, 32, data.length - 32);
        sha.digest(data, 12, 20);
        var sum = new Adler32();
        sum.update(data, 12, data.length - 12);
        ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN).putInt(8, (int)sum.getValue());
    }

    static String render(ClassDef c) throws Exception {
        // 与 RadioPatch 的 v 寄存器同理，.end local pN 的行尾注释仅由反汇编器推导。
        return RadioPatch.render(c).replaceAll("(?m)^( +\\.(?:end|restart) local p[0-9]+) +# .*$", "$1");
    }

    public static void main(String[] args) throws Exception {
        var ops = Opcodes.forDexVersion(39);
        var source = DexFileFactory.loadDexFile(args[0], ops);
        var extra = DexFileFactory.loadDexFile(args[1], ops);
        var expected = new HashMap<String,ClassDef>();
        var flags = policies(source);
        flags.put(key(FIELD), 2);
        for (var row : extra.getClasses()) {
            var c = helper(row);
            if (expected.put(c.getType(), c) != null) throw new AssertionError(c);
            for (var f : c.getFields()) flags.put(key(f), 2);
            for (var m : c.getMethods()) flags.put(key(m), 2);
        }
        for (var row : source.getClasses()) {
            ClassDef c = ImmutableClassDef.of(row);
            if (MANAGER.equals(c.getType())) c = manager(c, expected.get(FACE));
            if (expected.put(c.getType(), c) != null) throw new AssertionError(c);
        }
        var pool = new DexPool(ops);
        expected.values().forEach(pool::internClass);
        var store = new MemoryDataStore();
        pool.writeTo(store);
        var data = store.getData();
        restore(data, ops, flags);
        Files.write(Path.of(args[2]), data);
        var result = DexFileFactory.loadDexFile(args[2], ops);
        if (!policies(result).equals(flags)) throw new AssertionError("hiddenapi 回读不符");
        int code = CheckOutgoing.verify(result);
        if (code != CheckOutgoing.verify(source) + CheckOutgoing.verify(extra)) throw new AssertionError("代码项计数不符");
        var cp = new ClassPath(new DexClassProvider(result));
        var remaining = new HashSet<>(ENTRIES);
        for (var row : result.getClasses()) {
            var c = ImmutableClassDef.of(row);
            var want = expected.remove(c.getType());
            if (want == null || want.getAccessFlags() != c.getAccessFlags() ||
                !RadioPatch.policies(want).equals(RadioPatch.policies(c)) ||
                (!render(want).equals(render(c)) &&
                 !render(CheckTouch.withDefaults(want)).equals(render(CheckTouch.withDefaults(c)))))
                throw new AssertionError(c.getType());
            if (MANAGER.equals(c.getType())) for (var m : c.getMethods()) if (remaining.remove(signature(m))) {
                var error = new MethodAnalyzer(cp, m, null, false).getAnalysisException();
                if (error != null) throw error;
            }
        }
        if (!expected.isEmpty() || !remaining.isEmpty()) throw new AssertionError(remaining);
        System.out.printf("回读 %d 个类、%d 个成员及策略、%d 个代码项，分析 %d 个人脸入口%n",
            result.getClasses().size(), flags.size(), code, ENTRIES.size());
    }
}
