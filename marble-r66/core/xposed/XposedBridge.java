package de.robv.android.xposed;

import android.util.Log;

import cn.syhx.marblehook.core.MarbleHookRuntime;

import java.lang.reflect.Constructor;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Member;
import java.lang.reflect.Method;
import java.util.HashSet;
import java.util.Set;

public final class XposedBridge {
    private static final String TAG = "MarbleHook";
    public static final int XPOSED_BRIDGE_VERSION = 93;
    public static final ClassLoader BOOTCLASSLOADER = ClassLoader.getSystemClassLoader();

    private XposedBridge() {
    }

    public static int getXposedVersion() {
        return XPOSED_BRIDGE_VERSION;
    }

    public static void log(String text) {
        Log.i(TAG, text == null ? "null" : text);
    }

    public static void log(Throwable t) {
        Log.e(TAG, "Throwable", t);
    }

    public static XC_MethodHook.Unhook hookMethod(Member hookMethod, XC_MethodHook callback) {
        if (hookMethod == null) {
            throw new IllegalArgumentException("hookMethod must not be null");
        }
        if (callback == null) {
            throw new IllegalArgumentException("callback must not be null");
        }
        return MarbleHookRuntime.hookMethod(hookMethod, callback);
    }

    public static void unhookMethod(Member hookMethod, XC_MethodHook callback) {
        if (hookMethod != null && callback != null) {
            MarbleHookRuntime.unhookMethod(hookMethod, callback);
        }
    }

    public static Set<XC_MethodHook.Unhook> hookAllMethods(Class<?> hookClass, String methodName,
                                                         XC_MethodHook callback) {
        Set<XC_MethodHook.Unhook> unhooks = new HashSet<>();
        for (Method method : hookClass.getDeclaredMethods()) {
            if (method.getName().equals(methodName)) {
                unhooks.add(hookMethod(method, callback));
            }
        }
        return unhooks;
    }

    public static Set<XC_MethodHook.Unhook> hookAllConstructors(Class<?> hookClass, XC_MethodHook callback) {
        Set<XC_MethodHook.Unhook> unhooks = new HashSet<>();
        for (Constructor<?> ctor : hookClass.getDeclaredConstructors()) {
            unhooks.add(hookMethod(ctor, callback));
        }
        return unhooks;
    }

    public static Object invokeOriginalMethod(Member method, Object thisObject, Object[] args)
            throws NullPointerException, IllegalAccessException, IllegalArgumentException, InvocationTargetException {
        return MarbleHookRuntime.invokeOriginalMethod(method, thisObject, args);
    }
}
