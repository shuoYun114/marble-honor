import com.android.tools.smali.baksmali.Adaptors.ClassDefinition;
import com.android.tools.smali.baksmali.BaksmaliOptions;
import com.android.tools.smali.baksmali.formatter.BaksmaliWriter;
import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.analysis.ClassPath;
import com.android.tools.smali.dexlib2.analysis.DexClassProvider;
import com.android.tools.smali.dexlib2.analysis.MethodAnalyzer;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.immutable.*;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import com.android.tools.smali.smali.Smali;
import com.android.tools.smali.smali.SmaliOptions;
import java.io.StringWriter;
import java.nio.file.*;
import java.util.*;

// 只汇编选中的方法，合回原类时保留方法声明、注解和隐藏 API 元数据。
class OwnerPatch {
    static final String PKG = "Lcom/android/server/lights/";
    static final String SERVICE = PKG + "HwLightsService;";
    static final String HANDLER = PKG + "HwLightsService$HnBrightnessHandler;";
    static final String OWNER = PKG + "MarbleBrightnessOwner;";
    static final String FIELD = SERVICE + "->mMarbleBrightnessOwner:" + OWNER;

    // CheckTouch.render 会跳过手势入口，这里也要逐指令核对该入口。
    static String render(ClassDef cls) throws Exception {
        var text = new StringWriter();
        var options = new BaksmaliOptions();
        options.accessorComments = false;
        options.sequentialLabels = true;
        try (var writer = new BaksmaliWriter(text)) {
            new ClassDefinition(options, cls).writeTo(writer);
        }
        return text.toString();
    }

    static String method(String cls, String signature) {
        String header = ".method " + signature + "\n";
        int start = cls.indexOf(header);
        if (start < 0 || cls.lastIndexOf(header) != start) throw new IllegalStateException(signature);
        return cls.substring(start, cls.indexOf(".end method", start)) + ".end method\n";
    }

    static String replace(String code, String from, String to, int count) {
        if ((code.length() - code.replace(from, "").length()) / from.length() != count)
            throw new IllegalStateException(from);
        return code.replace(from, to);
    }

    static String createOwner(String user, String tmp) {
        return "\n    new-instance " + tmp + ", " + OWNER
             + "\n    invoke-direct {" + tmp + ", " + user + "}, " + OWNER + "-><init>(I)V"
             + "\n    iput-object " + tmp + ", p0, " + FIELD + "\n";
    }

    // v2 是本次调用捕获的归属。消息用 obj 绑定归属，arg2 原样传浮点位。
    // 同一用户下串行采样、恢复和入队，避免恢复线程读旧值后删除新帧。
    // 锁只用于发送方法，Handler 写设置与切换用户时不用此锁。
    static String sender(String source, boolean replay) {
        String sig = "protected sendUpdateaAutoBrightnessDbMsg(" + (replay ? "" : "Z") + ")V";
        method(source, sig);
        String sample = replay ? """
                iget-object v0, v2, %s->sample:Ljava/lang/Float;
                if-eqz v0, :done
                invoke-virtual {v0}, Ljava/lang/Float;->floatValue()F
                move-result v0
                iget-boolean v4, p0, %s->mIsDefaultDisplayBrightness:Z
                """.formatted(OWNER, SERVICE) : """
                iget v0, p0, Lcom/android/server/lights/LightsService;->mLcdBrightness:F
                invoke-static {v0}, Ljava/lang/Float;->valueOf(F)Ljava/lang/Float;
                move-result-object v1
                iput-object v1, v2, %s->sample:Ljava/lang/Float;
                move v4, p1
                """.formatted(OWNER);
        return """
                .method %s
                    .locals 5
                    iget-object v2, p0, %s
                    if-eqz v2, :skip
                    monitor-enter v2
                    :start
                    %s
                    iget-boolean v1, p0, Lcom/android/server/lights/LightsService;->mWriteAutoBrightnessDbEnable:Z
                    if-eqz v1, :done
                    iget-boolean v1, p0, %s->mAutoBrightnessEnabled:Z
                    if-eqz v1, :done
                    iget-object v3, p0, %s->mUpdateBrightnessHandler:%s
                    if-eqz v3, :done
                    const/4 v1, 0x0
                    invoke-virtual {v3, v1, v2}, Landroid/os/Handler;->removeMessages(ILjava/lang/Object;)V
                    invoke-static {v0}, Ljava/lang/Float;->floatToRawIntBits(F)I
                    move-result v0
                    invoke-virtual {v3, v1, v4, v0, v2}, Landroid/os/Handler;->obtainMessage(IIILjava/lang/Object;)Landroid/os/Message;
                    move-result-object v3
                    invoke-virtual {v3}, Landroid/os/Message;->sendToTarget()V
                    :done
                    monitor-exit v2
                    :end
                    :skip
                    return-void
                    :failure
                    move-exception v1
                    monitor-exit v2
                    throw v1
                    .catchall {:start .. :end} :failure
                .end method
                """.formatted(sig, FIELD, sample, SERVICE, SERVICE, HANDLER);
    }

    static String service(String src) {
        String init = method(src, "public constructor <init>(Landroid/content/Context;)V");
        String user = "iput v0, p0, " + SERVICE + "->mCurrentUserId:I";
        // v1 在下一行仍须为 true，使用之前已经是 null 的 v3 并还原。
        init = replace(init, user, user + createOwner("v0", "v3") + "    const/4 v3, 0x0\n", 1);
        String change = method(src, "protected updateCurrentUserId(I)V");
        user = "iput p1, p0, " + SERVICE + "->mCurrentUserId:I";
        change = replace(change, user, "iget v0, p0, " + SERVICE + "->mCurrentUserId:I\n"
                + "    if-eq v0, p1, :same_user\n    iget-object v1, p0, " + FIELD + "\n    "
                + user + createOwner("p1", "v0") + """
                    if-eqz v1, :same_user
                    iget-object v0, p0, %s->mUpdateBrightnessHandler:%s
                    if-eqz v0, :same_user
                    const/4 p1, 0x0
                    invoke-virtual {v0, p1, v1}, Landroid/os/Handler;->removeMessages(ILjava/lang/Object;)V
                    const/4 p1, 0x2
                    invoke-virtual {v0, p1, v1}, Landroid/os/Handler;->removeMessages(ILjava/lang/Object;)V
                    :same_user
                """.formatted(SERVICE, HANDLER), 1);
        String end = method(src, "protected hwNotifyAutoBrightnessDbMsgStatus(Z)V");
        end = replace(end, ".registers 3", ".registers 4\n    iget-object v1, p0, " + FIELD, 1);
        end = replace(end, ", p0, " + SERVICE + "->mInAutoBrightnessDimmingScene:Z",
                ", v1, " + OWNER + "->mInAutoBrightnessDimmingScene:Z", 3);
        end = replace(end, "{p1, v0}, Landroid/os/Handler;->removeMessages(I)V",
                "{p1, v0, v1}, Landroid/os/Handler;->removeMessages(ILjava/lang/Object;)V", 1);
        end = replace(end, "invoke-virtual {p1, v0}, Landroid/os/Handler;->sendEmptyMessage(I)Z", """
                invoke-virtual {p1, v0, v1}, Landroid/os/Handler;->obtainMessage(ILjava/lang/Object;)Landroid/os/Message;
                    move-result-object p1
                    invoke-virtual {p1}, Landroid/os/Message;->sendToTarget()V""", 1);
        return ".class public " + SERVICE + "\n.super Ljava/lang/Object;\n.field volatile mMarbleBrightnessOwner:"
                + OWNER + "\n" + init + change + end + sender(src, false) + sender(src, true);
    }

    static String handler(String src) {
        String code = method(src, "public handleMessage(Landroid/os/Message;)V");
        code = replace(code, ".registers 12", ".registers 13", 1);
        // 新增的 v10 贯穿整个处理过程。非写库消息不解析 obj，也不改动 arg2。
        String what = "iget v0, p1, Landroid/os/Message;->what:I";
        code = replace(code, what, what + "\n" + """
                    const/4 v10, 0x0
                    if-eqz v0, :check_owner
                    const/4 v2, 0x2
                    if-ne v0, v2, :dispatch
                    :check_owner
                    iget-object v10, p1, Landroid/os/Message;->obj:Ljava/lang/Object;
                    iget-object v2, p0, %s->this$0:%s
                    iget-object v2, v2, %s
                    if-ne v10, v2, :discard
                    check-cast v10, %s
                    if-eqz v0, :dispatch
                    iget-boolean v2, v10, %s->hasFrame:Z
                    if-nez v2, :dispatch
                    :discard
                    return-void
                    :dispatch
                """.formatted(HANDLER, SERVICE, FIELD, OWNER, OWNER), 1);
        code = replace(code, """
                iget-object p1, p1, Landroid/os/Message;->obj:Ljava/lang/Object;

                    check-cast p1, Ljava/lang/Float;

                    invoke-virtual {p1}, Ljava/lang/Float;->floatValue()F""", """
                iget p1, p1, Landroid/os/Message;->arg2:I
                    invoke-static {p1}, Ljava/lang/Float;->intBitsToFloat(I)F""", 1);
        // 原厂的屏幕条件、精度换算、暗光修正、取整及 Settings 调用均保留。
        String access = "iget-object %1$s, p0, " + HANDLER + "->this$0:" + SERVICE + "\n\n"
                      + "    invoke-static {%1$s%2$s}, " + SERVICE + "->-$$Nest$f%3$s%4$s(" + SERVICE + "%5$s)%6$s";
        for (String spec : List.of("v0 mBrightnessFloatLastFrame F 2", "v0 mBrightnessLastFrame F 1",
                "v3 mBrightnessLastFrameNotSkip F 1", "v3 mInAutoBrightnessDimmingScene Z 1",
                "v0 mInAutoBrightnessDimmingScene Z 1", "p0 mCurrentUserId I 3", "v2 mCurrentUserId I 1")) {
            var f = spec.split(" ");
            String getter = access.formatted(f[0], "", "get", f[1], "", f[2]) + "\n\n    move-result " + f[0];
            code = replace(code, getter, (f[2].equals("Z") ? "iget-boolean " : "iget ")
                    + f[0] + ", v10, " + OWNER + "->" + f[1] + ":" + f[2], Integer.parseInt(f[3]));
        }
        for (String field : List.of("mBrightnessLastFrame", "mBrightnessFloatLastFrame", "mBrightnessLastFrameNotSkip")) {
            boolean last = field.equals("mBrightnessFloatLastFrame");
            String reg = last ? "p1" : "v5";
            String setter = access.formatted("v0", ", " + reg, "put", field, "F", "V");
            String save = "iput " + reg + ", v10, " + OWNER + "->" + field + ":F";
            if (last) save += "\n    const/4 v0, 0x1\n    iput-boolean v0, v10, " + OWNER + "->hasFrame:Z";
            code = replace(code, setter, save, 1);
        }
        return ".class final " + HANDLER + "\n.super Landroid/os/Handler;\n" + code;
    }

    static ClassDef merge(ClassDef original, ClassDef patch, int count) {
        var methods = new ArrayList<Method>();
        var fields = new ArrayList<Field>();
        int changes = 0;
        for (var field : original.getFields()) fields.add(field);
        for (var field : patch.getFields()) fields.add(field);
        for (var m : original.getMethods()) {
            for (var candidate : patch.getMethods()) {
                if (!m.equals(candidate)) continue;
                changes++;
                m = new ImmutableMethod(m.getDefiningClass(), m.getName(), m.getParameters(), m.getReturnType(),
                        m.getAccessFlags(), m.getAnnotations(), m.getHiddenApiRestrictions(), candidate.getImplementation());
            }
            methods.add(m);
        }
        if (changes != count) throw new IllegalStateException(original.getType());
        return new ImmutableClassDef(original.getType(), original.getAccessFlags(), original.getSuperclass(),
                original.getInterfaces(), original.getSourceFile(), original.getAnnotations(), fields, methods);
    }

    public static void main(String[] args) throws Exception {
        var original = MergeTouch.read(args[0]);
        if (original.size() != 5747 || original.containsKey(OWNER)) throw new IllegalStateException();
        var output = Path.of(args[2]);
        var root = output.getParent();
        var service = Files.writeString(root.resolve("Service.smali"), service(render(original.get(SERVICE))));
        var handler = Files.writeString(root.resolve("Handler.smali"), handler(render(original.get(HANDLER))));
        var options = new SmaliOptions();
        options.apiLevel = 28;
        options.jobs = 1;
        options.outputDexFile = root.resolve("owner.dex").toString();
        if (!Smali.assemble(options, args[1], service.toString(), handler.toString()))
            throw new IllegalStateException("无法汇编亮度方法");
        var patch = MergeTouch.read(options.outputDexFile);
        if (!patch.keySet().equals(Set.of(OWNER, SERVICE, HANDLER))) throw new IllegalStateException();
        original.put(SERVICE, merge(original.get(SERVICE), patch.get(SERVICE), 5));
        original.put(HANDLER, merge(original.get(HANDLER), patch.get(HANDLER), 1));
        original.put(OWNER, patch.get(OWNER));
        var pool = new DexPool(MergeTouch.OPS);
        for (var cls : original.values()) pool.internClass(cls);
        var store = new FileDataStore(output.toFile());
        try { pool.writeTo(store); } finally { store.close(); }
        var result = MergeTouch.read(args[2]);
        if (!original.keySet().equals(result.keySet())) throw new IllegalStateException("类列表变化");
        for (var key : original.keySet()) {
            if (!render(original.get(key)).equals(render(result.get(key)))) throw new IllegalStateException(key);
        }
        // 在最终 DEX 上分析所有改动方法及新增的构造函数。
        var dex = DexFileFactory.loadDexFile(args[2], MergeTouch.OPS);
        var path = new ClassPath(new DexClassProvider(dex));
        int checked = 0;
        for (var cls : patch.values()) {
            for (var candidate : cls.getMethods()) {
                for (var method : result.get(cls.getType()).getMethods()) {
                    if (!method.equals(candidate)) continue;
                    var analyzer = new MethodAnalyzer(path, method, null, false);
                    if (analyzer.getAnalysisException() != null) throw analyzer.getAnalysisException();
                    checked++;
                }
            }
        }
        if (checked != 7) throw new IllegalStateException("亮度方法数 " + checked);
        System.out.println("自动亮度归属回读核对 " + result.size() + " 个类，分析 " + checked + " 个方法");
    }
}
