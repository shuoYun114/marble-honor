package cn.syhx.marblecheck;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.zip.*;
import cn.syhx.marblehook.Scope;
import cn.syhx.marblehook.gallery.GalleryCompat;
import de.robv.android.xposed.*;
import de.robv.android.xposed.callbacks.XC_LoadPackage;

class Replay {
    static XC_MethodHook start(String pkg, String process) {
        XC_LoadPackage.LoadPackageParam app = new XC_LoadPackage.LoadPackageParam();
        app.packageName = pkg;
        app.processName = process;
        XposedHelpers.callback = null;
        new GalleryCompat().handleLoadPackage(app);
        return XposedHelpers.callback;
    }

    public static void main(String[] args) throws Throwable {
        assert Scope.fixed("wallet-compat", "com.android.se");
        assert Scope.fixed("wallet-compat", "android");
        assert !Scope.fixed("gallery-compat", "com.android.se");
        assert !Scope.fixed("wallet-compat", "com.miui.tsmclient");
        assert Scope.key("gallery-compat", "com.miui.mediaeditor").equals("marble_scope_gallery-compat_com.miui.mediaeditor");
        String pkg = "com.miui.mediaeditor";
        assert start(pkg, pkg+":pushservice") == null;
        assert start(pkg, pkg+":editor_service") == null;
        assert start("other", pkg) == null;
        assert start("com.miui.gallery", "com.miui.gallery") != null;
        assert start("com.miui.gallery", "com.miui.gallery:widgetProvider") == null;
        for (String proc : new String[]{pkg, pkg+":photo_editor"}) {
            XC_MethodHook hook = start(pkg, proc);
            assert hook != null;
            String missing = "Method getOrCreateActivityResourcesStructLocked with parameters [interface android.os.IBinder] not found in null";
            for (Throwable error : new Throwable[]{null, new RuntimeException(new NoSuchMethodException("other")),
                    new RuntimeException(new SecurityException(missing)), new IllegalStateException("other")}) {
                var p = new XC_MethodHook.MethodHookParam();
                hook.dispatchBefore(p);
                assert !p.returnEarly;
                if (error != null) p.setThrowable(error);
                hook.dispatchAfter(p);
                assert p.getThrowable() == error;
            }
            var first = new XC_MethodHook.MethodHookParam();
            first.args = new Object[]{"token", "original", "wrapper"};
            first.setThrowable(new RuntimeException(new NoSuchMethodException(missing)));
            hook.dispatchAfter(first);
            assert !first.hasThrowable() && first.args[1].equals("original") && first.args[2].equals("wrapper");
            var reopened = new XC_MethodHook.MethodHookParam();
            hook.dispatchBefore(reopened);
            assert reopened.returnEarly && !reopened.hasThrowable();
        }
        byte[] logs = ("Process: com.miui.mediaeditor:photo_editor, PID: 222\n" +
            "Caused by: java.lang.NoSuchMethodException: Method getOrCreateActivityResourcesStructLocked\n" +
            "Process: com.android.se, PID: 333\nsync Ese failed\nsecret-test-data").getBytes(StandardCharsets.UTF_8);
        String report = Report.scan(new ByteArrayInputStream(logs));
        assert report.contains("安全元件进程异常记录 × 1") && report.contains("卡片同步失败 × 1");
        assert report.contains("外部编辑进程异常记录 × 1") && !report.contains("主进程");
        assert !report.contains("secret-test-data") && !report.contains("333");
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try (ZipOutputStream zip = new ZipOutputStream(bytes)) {
            zip.putNextEntry(new ZipEntry("bugreport-sample.txt"));
            zip.write(logs);
        }
        assert report.equals(Report.scan(new ByteArrayInputStream(bytes.toByteArray())));
        System.out.println("Scope, both editor entry points, error propagation, reopen, text and ZIP diagnostics passed");
    }
}
