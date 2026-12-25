package test;

import cn.syhx.marblehook.core.MarbleHookRuntime;
import cn.syhx.marblehook.core.MarbleHookRuntime.ModuleSpec;
import cn.syhx.marblehook.Scope;
import de.robv.android.xposed.IXposedHookLoadPackage;
import de.robv.android.xposed.callbacks.XC_LoadPackage;
import java.lang.reflect.Method;
import java.util.*;
import java.nio.file.*;
import android.content.Context;
import android.content.pm.ApplicationInfo;
import android.provider.Settings;

public class RuntimeReplay implements IXposedHookLoadPackage {
    static int calls;
    static String pkg;
    public void handleLoadPackage(XC_LoadPackage.LoadPackageParam app) {
        calls++;
        pkg = app.packageName;
    }
    static void run(ModuleSpec spec, Context ctx, String name, String process, int expected) throws Exception {
        Method dispatch = MarbleHookRuntime.class.getDeclaredMethod("dispatchModules", List.class, String.class,
                String.class, ClassLoader.class, ApplicationInfo.class, Context.class);
        dispatch.setAccessible(true);
        dispatch.invoke(null, List.of(spec), name, process, RuntimeReplay.class.getClassLoader(), null, ctx);
        assert calls == expected : name + " / " + calls;
    }
    public static void main(String[] args) throws Exception {
        Context ctx = new Context();
        String target = "sample.app";
        String a = "sample.approved";
        var entries = List.of(RuntimeReplay.class.getName());
        ModuleSpec first = new ModuleSpec(a, args[0], entries, Set.of(target), false);
        Settings.Global.data.put(Scope.key(a, target), 1);
        run(first, ctx, target, target, 0);  // not installed
        ApplicationInfo app = new ApplicationInfo();
        ctx.pm.app = app;
        app.enabled = true;
        app.publicSourceDir = args[1];
        run(first, ctx, target, target, 0);  // different bytes
        Files.copy(Path.of(args[0]),Path.of(args[1]),StandardCopyOption.REPLACE_EXISTING);
        app.splitPublicSourceDirs = new String[]{args[1]};
        run(first, ctx, target, target, 0);
        app.splitPublicSourceDirs = null;
        app.enabled = false;
        run(first, ctx, target, target, 0);
        app.enabled = true;
        Settings.Global.data.clear();
        run(first, ctx, target, target, 0);  // default off
        Settings.Global.data.put(Scope.key(a, target), 1);
        run(first, ctx, "not.registered", "not.registered", 0);
        run(first, ctx, target, target+":other", 0);
        run(first, ctx, target, target, 1);
        assert target.equals(pkg);
        run(first, ctx, target, target, 1);  // once per package and module
        String second = "sample.second";
        ModuleSpec another = new ModuleSpec(second,args[0],entries,Set.of(target),false);
        run(another,ctx,target,target,1);
        Settings.Global.data.put(Scope.key(second,target),1);
        ctx.pm.app = null;
        run(another,ctx,target,target,1);  // removed
        ctx.pm.app = app;
        run(another,ctx,target,target,2);
        Settings.Global.data.put(Scope.key("wallet-compat", "com.android.se"), 0);
        Settings.Global.data.put(Scope.key("wallet-compat", "com.miui.tsmclient"), 0);
        ModuleSpec wallet = new ModuleSpec("wallet-compat",args[0],entries,Set.of("com.android.se","com.miui.tsmclient"),true);
        run(wallet,ctx,"com.miui.tsmclient","com.miui.tsmclient",2);
        run(wallet,ctx,"com.android.se","com.android.se",3);
        assert pkg.equals("com.android.se");
        System.out.println("Host callback dispatch passed. Android package manager and class loader are simulated.");
    }
}
