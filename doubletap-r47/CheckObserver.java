import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.iface.Method;
import com.android.tools.smali.dexlib2.immutable.ImmutableClassDef;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.Set;

// 用原方法替回三处修改，再按名称比对 DEX，包括 setGestureValue 本身。
class CheckObserver {
    static final String OWNER = "Lcom/android/server/policy/EasyWakeUpManager;";
    static final Set<String> CHANGED = Set.of("registerAutoCloseService()V", "saveTouchPointNodePath()V",
        "-$$Nest$mstartCountdownIfPossible(" + OWNER + "ZZ)V");

    static ClassDef restore(ClassDef before, ClassDef after) {
        var original = new HashMap<String, Method>();
        for (Method m : before.getMethods()) original.put(m.toString(), m);
        var methods = new ArrayList<Method>();
        int count = 0;
        for (Method m : after.getMethods()) {
            var key = m.toString().substring(OWNER.length() + 2);
            if (CHANGED.contains(key)) {
                var old = original.get(m.toString());
                if (old == null || old.getAccessFlags() != m.getAccessFlags()) throw new AssertionError(key);
                m = old;
                count++;
            }
            methods.add(m);
        }
        if (count != CHANGED.size()) throw new AssertionError(count);
        return new ImmutableClassDef(after.getType(), after.getAccessFlags(), after.getSuperclass(),
            after.getInterfaces(), after.getSourceFile(), after.getAnnotations(), after.getFields(), methods);
    }

    static String render(ClassDef cls) throws Exception {
        // 换一个仅用于比较的类名，避免 r46 的检查函数忽略 HAL 方法。
        if (cls.getType().equals(OWNER)) {
            cls = new ImmutableClassDef("LCheckObserver;", cls.getAccessFlags(), cls.getSuperclass(),
                cls.getInterfaces(), cls.getSourceFile(), cls.getAnnotations(), cls.getFields(), cls.getMethods());
        }
        return CheckTouch.render(cls);
    }

    public static void main(String[] args) throws Exception {
        var ops = Opcodes.forDexVersion(39);
        var before = DexFileFactory.loadDexFile(args[0], ops);
        var after = new HashMap<String, ClassDef>();
        for (var c : DexFileFactory.loadDexFile(args[1], ops).getClasses()) after.put(c.getType(), c);
        if (!after.containsKey(OWNER)) throw new AssertionError(OWNER);
        for (var c : before.getClasses()) {
            var other = after.remove(c.getType());
            if (c.getType().equals(OWNER)) other = restore(c, other);
            if (!render(c).equals(render(other))) throw new AssertionError(c.getType());
        }
        if (!after.isEmpty()) throw new AssertionError(after.keySet());
        System.out.println("已核对 " + before.getClasses().size() + " 个类");
    }
}
