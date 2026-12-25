import com.android.tools.smali.baksmali.Adaptors.ClassDefinition;
import com.android.tools.smali.baksmali.BaksmaliOptions;
import com.android.tools.smali.baksmali.formatter.BaksmaliWriter;
import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.immutable.ImmutableClassDef;
import com.android.tools.smali.dexlib2.immutable.ImmutableField;
import com.android.tools.smali.dexlib2.immutable.value.ImmutableEncodedValueFactory;
import java.util.ArrayList;
import java.io.StringWriter;
import java.util.HashMap;

// 把 DEX 索引还原为名称后比较所有类，单独排除唯一需要替换的方法体。
class CheckTouch {
    private static final String TARGET = "Lcom/android/server/policy/EasyWakeUpManager;";
    private static final String METHOD = ".method public setGestureValue(Ljava/lang/String;I)V";

    // DEX 允许省略静态字段列表末尾的默认值。仅在出现差异时规范化这些字段。
    static ClassDef withDefaults(ClassDef cls) {
        var fields = new ArrayList<ImmutableField>();
        for (var f : cls.getStaticFields()) {
            var value = f.getInitialValue();
            if (value == null) value = ImmutableEncodedValueFactory.defaultValueForType(f.getType());
            fields.add(new ImmutableField(f.getDefiningClass(), f.getName(), f.getType(), f.getAccessFlags(),
                value, f.getAnnotations(), f.getHiddenApiRestrictions()));
        }
        return new ImmutableClassDef(cls.getType(), cls.getAccessFlags(), cls.getSuperclass(),
            cls.getInterfaces(), cls.getSourceFile(), cls.getAnnotations(), fields, cls.getInstanceFields(),
            cls.getDirectMethods(), cls.getVirtualMethods());
    }

    static String render(ClassDef cls) throws Exception {
        var text = new StringWriter();
        var options = new BaksmaliOptions();
        options.accessorComments = false;
        options.sequentialLabels = true;
        try (var writer = new BaksmaliWriter(text)) {
            new ClassDefinition(options, cls).writeTo(writer);
        }
        String s = text.toString();
        if (cls.getType().equals(TARGET)) {
            int start = s.indexOf(METHOD);
            if (start < 0 || start != s.lastIndexOf(METHOD)) throw new IllegalStateException(METHOD);
            s = s.substring(0, start) + s.substring(s.indexOf(".end method", start));
        }
        return s;
    }

    public static void main(String[] args) throws Exception {
        var ops = Opcodes.forDexVersion(39);
        var old = DexFileFactory.loadDexFile(args[0], ops);
        var after = new HashMap<String, ClassDef>();
        for (var cls : DexFileFactory.loadDexFile(args[1], ops).getClasses()) after.put(cls.getType(), cls);
        if (!after.containsKey(TARGET)) throw new IllegalStateException(TARGET);
        int changes = 0;
        for (var cls : old.getClasses()) {
            var other = after.remove(cls.getType());
            String a = render(cls), b = render(other);
            if (!a.equals(b) && render(withDefaults(cls)).equals(render(withDefaults(other)))) continue;
            if (!a.equals(b) && ++changes <= 5) {
                int i = 0;
                while (i < Math.min(a.length(), b.length()) && a.charAt(i) == b.charAt(i)) i++;
                System.err.println(cls.getType() + " " + a.substring(i, Math.min(a.length(), i + 72))
                    + " -> " + b.substring(i, Math.min(b.length(), i + 72)));
            }
        }
        if (!after.isEmpty() || changes != 0) throw new IllegalStateException("额外变化：" + changes);
        System.out.println("已核对 " + old.getClasses().size() + " 个类");
    }
}
