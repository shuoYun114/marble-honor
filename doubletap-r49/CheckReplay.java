import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.iface.Method;
import com.android.tools.smali.dexlib2.immutable.ImmutableClassDef;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Set;

// 恢复两个目标方法后，逐类比较全部字段、指令和注解。
class CheckReplay {
    public static void main(String[] args) throws Exception {
        var owner = "Lcom/android/server/policy/EasyWakeUpManager";
        var expected = new HashSet<>(Set.of(owner + ";->registerBroadcastReceiver()V",
            owner + "$1;->onReceive(Landroid/content/Context;Landroid/content/Intent;)V"));
        var ops = Opcodes.forDexVersion(39);
        var before = DexFileFactory.loadDexFile(args[0], ops);
        var after = new HashMap<String, ClassDef>();
        for (var cls : DexFileFactory.loadDexFile(args[1], ops).getClasses()) after.put(cls.getType(), cls);
        for (var cls : before.getClasses()) {
            var other = after.remove(cls.getType());
            if (cls.getType().equals(owner + ";") || cls.getType().equals(owner + "$1;")) {
                var original = new HashMap<String, Method>();
                for (var m : cls.getMethods()) original.put(m.toString(), m);
                var methods = new ArrayList<Method>();
                for (var m : other.getMethods()) {
                    if (expected.remove(m.toString())) {
                        var old = original.get(m.toString());
                        if (m.getAccessFlags() != old.getAccessFlags() || !m.getAnnotations().equals(old.getAnnotations()))
                            throw new AssertionError(m);
                        m = old;
                    }
                    methods.add(m);
                }
                other = new ImmutableClassDef(other.getType(), other.getAccessFlags(), other.getSuperclass(),
                    other.getInterfaces(), other.getSourceFile(), other.getAnnotations(), other.getFields(), methods);
            }
            if (!CheckObserver.render(cls).equals(CheckObserver.render(other))) throw new AssertionError(cls.getType());
        }
        if (!expected.isEmpty() || !after.isEmpty()) throw new AssertionError(expected);
        System.out.println("双击启动同步已核对 " + before.getClasses().size() + " 个类");
    }
}
