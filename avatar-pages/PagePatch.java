import java.util.*;
import java.io.File;
import com.android.tools.smali.dexlib2.*;
import com.android.tools.smali.dexlib2.analysis.*;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.immutable.*;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import com.android.tools.smali.smali.Smali;
import com.android.tools.smali.smali.SmaliOptions;

// 只处理独立的 classes2.dex，不生成或重签 APK。
class PagePatch {
    static final String PREFIX = "Lcom/hihonor/magicvoice/yoyoavatar/";
    static final String REPO = PREFIX+"repository/AvatarRemoteRepository;";
    static final String CB = PREFIX+"repository/AvatarRemoteRepository$a;";
    static final Set<String> REPLACED = Set.of(
        REPO+"->g(ILcom/hihonor/hianalyticsfile/s01;ZLjava/lang/String;)V",
        CB+"->onSuccess("+PREFIX+"bean/response/AvatarResources;)V",
        CB+"->onFail(Ljava/lang/String;Ljava/lang/String;)V");
    static final Set<String> FIELDS = Set.of(CB+"->marbleConsumed:Z", CB+"->marbleExpectedPages:I");
    static final Set<String> ADDED = Set.of(CB+"->marbleClaimPage()Z",
        REPO+"->marbleBeginPages(Landroid/content/Context;Z)I");

    static ClassDef combine(ClassDef before, ClassDef extra, Set<String> changes) {
        var methods = new ArrayList<Method>();
        var fields = new ArrayList<Field>();
        before.getFields().forEach(fields::add);
        var updates = new HashMap<String,Method>();
        for (var m : extra.getMethods()) {
            String key = m.toString();
            if (REPLACED.contains(key)) updates.put(key,m);
            else if (ADDED.contains(key) && AccessFlags.PRIVATE.isSet(m.getAccessFlags())) {
                methods.add(m);
                changes.add(key);
            } else throw new AssertionError(m);
        }
        for (var f : extra.getFields()) {
            if (!FIELDS.contains(f.toString()) || f.getAccessFlags()!=2)
                throw new AssertionError(f);
            fields.add(f);
        }
        for (var m : before.getMethods()) {
            if (ADDED.contains(m.toString())) throw new AssertionError(m);
            var update = updates.remove(m.toString());
            if (update == null) methods.add(m);
            else {
                if (update.getAccessFlags()!=m.getAccessFlags()) throw new AssertionError(m);
                methods.add(new ImmutableMethod(m.getDefiningClass(),m.getName(),m.getParameters(),m.getReturnType(),
                    m.getAccessFlags(),m.getAnnotations(),m.getHiddenApiRestrictions(),update.getImplementation()));
                changes.add(m.toString());
            }
        }
        if (!updates.isEmpty()) throw new AssertionError(updates);
        return new ImmutableClassDef(before.getType(),before.getAccessFlags(),before.getSuperclass(),
            before.getInterfaces(),before.getSourceFile(),before.getAnnotations(),fields,methods);
    }

    public static void main(String[] args) throws Exception {
        var options = new SmaliOptions();
        options.apiLevel=28;
        options.jobs=1;
        options.outputDexFile=args[2];
        if (!Smali.assemble(options,args[3],args[4])) throw new AssertionError("头像分页方法汇编失败");
        var ops=Opcodes.forDexVersion(39);
        var src=DexFileFactory.loadDexFile(args[0],ops);
        var helpers = new HashMap<String,ClassDef>();
        for (var c : DexFileFactory.loadDexFile(args[2],ops).getClasses()) helpers.put(c.getType(),c);
        if (!helpers.keySet().equals(Set.of(REPO,CB))) throw new AssertionError(helpers.keySet());
        var expected = new HashMap<String,ClassDef>();
        var changed = new HashSet<String>();
        var pool = new DexPool(ops);
        for (var row : src.getClasses()) {
            ClassDef c = ImmutableClassDef.of(row);
            var helper = helpers.remove(c.getType());
            if (helper != null) c=combine(c,helper,changed);
            expected.put(c.getType(),c);
            pool.internClass(c);
        }
        if (!helpers.isEmpty() || !changed.containsAll(ADDED) || !changed.containsAll(REPLACED)
                || expected.size()!=1214) throw new AssertionError(changed);
        var out = new FileDataStore(new File(args[1]));
        try {pool.writeTo(out);} finally {out.close();}
        var dex = DexFileFactory.loadDexFile(args[1],ops);
        var cp = new ClassPath(new DexClassProvider(dex));
        int count=CheckOutgoing.verify(dex);
        if (count!=CheckOutgoing.verify(src)+ADDED.size() || dex.getFieldSection().size()!=src.getFieldSection().size()+FIELDS.size())
            throw new AssertionError(count);
        for (var row : dex.getClasses()) {
            var want=expected.remove(row.getType());
            var c=ImmutableClassDef.of(row);
            if (want==null || !RadioPatch.policies(want).equals(RadioPatch.policies(c)) ||
                (!RadioPatch.render(want).equals(RadioPatch.render(c)) &&
                 !RadioPatch.render(CheckTouch.withDefaults(want)).equals(RadioPatch.render(CheckTouch.withDefaults(c)))))
                throw new AssertionError(c);
            for (var m : c.getMethods()) if (changed.remove(m.toString())) {
                var error = new MethodAnalyzer(cp,m,null,false).getAnalysisException();
                if (error!=null) throw error;
            }
        }
        if (!expected.isEmpty() || !changed.isEmpty()) throw new AssertionError(changed);
        System.out.println("头像分页回读 1214 个类，核对 "+count+" 个代码项，分析 5 个方法");
    }
}
