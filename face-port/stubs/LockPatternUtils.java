package com.android.internal.widget;
public class LockPatternUtils {
    public static int strong;
    public LockPatternUtils(android.content.Context context) {}
    public int getStrongAuthForUser(int user) { return strong; }
    public boolean isBiometricAllowedForUser(int user) { return strong == 0; }
}
