package com.android.server.policy;

import android.app.ActivityManager;
import android.content.Context;
import android.os.Handler;
import android.os.HwBinder;
import android.os.HwParcel;
import android.os.IHwBinder;
import android.provider.Settings;
import android.util.Slog;

// 原有调用方负责权限、设置持久化、自动关闭和切换用户时的同步。
final class MarbleTouch implements Runnable {
    private static final String TAG = "EasyWakeUpManager";
    private static final String HAL = "vendor.xiaomi.hw.touchfeature\u00401.0::ITouchFeature";
    private static MarbleTouch pending;
    private final Context context;
    private final Handler handler;
    private final int user;
    private final int enabled;
    private int retries;

    private MarbleTouch(Context context, Handler handler, int user, int enabled) {
        this.context = context;
        this.handler = handler;
        this.user = user;
        this.enabled = enabled;
    }

    static void apply(Context context, Handler handler, int flags) {
        if (flags < 0) return;
        int enabled = flags & 1;
        int current;
        try {
            current = ActivityManager.getCurrentUser();
        } catch (RuntimeException unavailable) {
            current = -1;
        }
        synchronized (MarbleTouch.class) {
            if (pending != null) {
                pending.handler.removeCallbacks(pending);
                pending = null;
            }
            if (send(enabled) || current < 0 || context == null || handler == null) return;
            pending = new MarbleTouch(context, handler, current, enabled);
            pending.schedule();
        }
    }

    private void schedule() {
        // 失败后最多追加三次，不阻塞当前线程等待服务上线。
        if (retries >= 3 || !handler.postDelayed(this, 500L << retries++)) pending = null;
    }

    @Override public void run() {
        boolean valid;
        try {
            valid = user == ActivityManager.getCurrentUser()
                    && enabled == Settings.Secure.getIntForUser(context.getContentResolver(),
                            "wakeup_double_switch_state", -1, user)
                    && user == ActivityManager.getCurrentUser();
        } catch (RuntimeException unavailable) {
            Slog.w(TAG, "TouchFeature retry settings unavailable");
            // 暂时无法确认时不下发，只用剩余重试次数，不能覆盖新请求。
            synchronized (MarbleTouch.class) {
                if (pending == this) schedule();
            }
            return;
        }
        synchronized (MarbleTouch.class) {
            // 设置读取期间如果已有新的调用，旧任务不可再写入。
            if (pending != this) return;
            if (!valid || send(enabled)) pending = null;
            else schedule();
        }
    }

    private static boolean send(int enabled) {
        IHwBinder service;
        try {
            service = HwBinder.getService(HAL, "default", false);
        } catch (Exception unavailable) {
            service = null;
        }
        if (service == null) {
            Slog.w(TAG, "TouchFeature unavailable for double tap");
            return false;
        }
        HwParcel request = new HwParcel();
        HwParcel reply = new HwParcel();
        try {
            request.writeInterfaceToken(HAL);
            request.writeInt32(0);
            request.writeInt32(14);
            request.writeInt32(enabled);
            service.transact(1, request, reply, 0);
            reply.verifySuccess();
            if (reply.readInt32() == 0) return true;
            Slog.w(TAG, "TouchFeature rejected double tap");
        } catch (Exception failure) {
            Slog.w(TAG, "TouchFeature double tap failed", failure);
        } finally {
            request.releaseTemporaryStorage();
            request.release();
            reply.release();
        }
        return false;
    }
}
