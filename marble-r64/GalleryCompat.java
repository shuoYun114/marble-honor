package cn.syhx.marblehook.gallery;

import android.view.LayoutInflater;
import de.robv.android.xposed.IXposedHookLoadPackage;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedHelpers;
import de.robv.android.xposed.callbacks.XC_LoadPackage;

public final class GalleryCompat implements IXposedHookLoadPackage {
    @Override public void handleLoadPackage(XC_LoadPackage.LoadPackageParam app) {
        if ("com.miui.mediaeditor".equals(app.packageName) && (app.packageName.equals(app.processName)
                || "com.miui.mediaeditor:photo_editor".equals(app.processName))) {
            // ExternalPhotoEditor extends PhotoEditor but runs in :photo_editor.
            // cd.b delegates to the original Resources, which the framework already tracks.
            XposedHelpers.findAndHookMethod("cd.f", app.classLoader, "d", android.os.IBinder.class,
                    android.content.res.Resources.class, "cd.b", new XC_MethodHook() {
                        private boolean missingUpdate;

                        @Override protected void beforeHookedMethod(MethodHookParam call) {
                            if (missingUpdate) call.setResult(null);
                        }

                        @Override protected void afterHookedMethod(MethodHookParam call) {
                            Throwable error = call.getThrowable();
                            if (error instanceof RuntimeException && error.getCause() instanceof NoSuchMethodException
                                    && String.valueOf(error.getCause().getMessage()).contains("getOrCreateActivityResourcesStructLocked")) {
                                missingUpdate = true;
                                call.setResult(null);
                            }
                        }
                    });
            return;
        }
        if (!"com.miui.gallery".equals(app.packageName) || !app.packageName.equals(app.processName)) return;
        // MIUIX assumes the direct superclass declares mFactory2. Honor adds another layer.
        XposedHelpers.findAndHookMethod("miuix.reflect.ReflectionHelper", app.classLoader,
                "setFieldValue", Class.class, Object.class, String.class, Object.class,
                new XC_MethodHook() {
                    @Override protected void beforeHookedMethod(MethodHookParam param) {
                        Object[] args = param.args;
                        if ("mFactory2".equals(args[2]) && args[1] instanceof LayoutInflater
                                && args[0] == args[1].getClass().getSuperclass()
                                && "com.android.internal.policy.PhoneLayoutInflater".equals(((Class<?>) args[0]).getName())) {
                            args[0] = LayoutInflater.class;
                        }
                    }
                });
    }
}
