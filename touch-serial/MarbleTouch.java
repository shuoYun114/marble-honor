package com.android.server.policy;

import android.app.ActivityManager;
import android.content.Context;
import android.os.Handler;
import android.os.HwBinder;
import android.os.HwParcel;
import android.os.IHwBinder;
import android.provider.Settings;
import android.util.Slog;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

// 原有调用方负责权限、设置持久化、自动关闭和切换用户时的同步。
final class MarbleTouch implements Runnable {
    private static final String TAG = "EasyWakeUpManager";
    private static final String HAL = "vendor.xiaomi.hw.touchfeature\u00401.0::ITouchFeature";
    // 单线程保持下发顺序，触控 HAL 阻塞时只保留最后一个等待请求。空闲时回收线程。
    private static final ScheduledThreadPoolExecutor worker = new ScheduledThreadPoolExecutor(1);
    static {
        worker.setRemoveOnCancelPolicy(true);
        worker.setKeepAliveTime(30, TimeUnit.SECONDS);
        worker.allowCoreThreadTimeOut(true);
    }
    private static MarbleTouch pending;
    private final Context context;
    private final int enabled;
    private final boolean manual;
    private static final int RESTORE = -1;
    private int user;
    private int retries;
    private ScheduledFuture<?> future;

    private MarbleTouch(Context context, int enabled, boolean manual) {
        this.manual = manual;
        this.context = context;
        this.enabled = enabled;
    }

    static void apply(Context context, Handler handler, int flags) {
        if (flags < 0) return;
        submit(new MarbleTouch(context, flags & 1, false));
    }

    // 仅由 setEasyWakeUpFlag 通过原权限检查后调用。初始化和设置观察器仍走 apply。
    static void manual(Context context, int flags) {
        if (flags >= 0) submit(new MarbleTouch(context, flags & 1, true));
    }

    // 开机广播只发起恢复。读设置及其异常处理由串行任务完成，不使用 Intent 附带的值。
    static void restore(Context context) {
        if (context != null) submit(new MarbleTouch(context, RESTORE, false));
    }

    private static void submit(MarbleTouch request) {
        // 先占据最新请求的位置。读取用户期间若又来了新请求，当前请求自行退出。
        synchronized (MarbleTouch.class) {
            // 手动开关可能先下发再写库。开机补读不能用旧设置取消首次下发。
            // 已经进入重试的请求也要重新读库，允许开机恢复接替它。
            if (request.enabled == RESTORE && pending != null && pending.manual
                    && pending.retries == 0) return;
            if (pending != null && pending.future != null) pending.future.cancel(false);
            pending = request;
        }
        try {
            request.user = ActivityManager.getCurrentUser();
        } catch (RuntimeException unavailable) {
            request.user = -1;
        }
        synchronized (MarbleTouch.class) {
            if (pending == request) request.schedule(0);
        }
    }

    private void schedule(long delay) {
        try {
            future = worker.schedule(this, delay, TimeUnit.MILLISECONDS);
        } catch (RuntimeException rejected) {
            pending = null;
            Slog.w(TAG, "TouchFeature scheduling failed", rejected);
        }
    }

    private boolean current() {
        synchronized (MarbleTouch.class) { return pending == this; }
    }

    private boolean deliver() {
        if (!current()) return true;
        int value = enabled;
        try {
            int now = ActivityManager.getCurrentUser();
            if (now < 0) return false;
            if (user >= 0 && user != now) return true;
            // 有权限的首次调用允许先于设置写入。重试、首次用户未知时必须由最新设置确认。
            if (enabled == RESTORE || retries != 0 || user < 0) {
                if (context == null) return true;
                if (user < 0) user = now;
                int setting = Settings.Secure.getIntForUser(context.getContentResolver(),
                        "wakeup_double_switch_state", -1, now);
                // Secure 暂时不可用也会返回缺省值。保留剩余机会，绝不向硬件传缺省值。
                if (setting == -1) return false;
                if (setting != 0 && setting != 1) return true;
                if (enabled != RESTORE && enabled != setting) return true;
                value = setting;
                int confirmed = ActivityManager.getCurrentUser();
                if (confirmed < 0) return false;
                if (now != confirmed) return true;
            }
        } catch (RuntimeException unavailable) {
            Slog.w(TAG, "TouchFeature retry settings unavailable");
            return false;
        }
        return !current() || send(value);
    }

    @Override public void run() {
        boolean done = deliver();
        synchronized (MarbleTouch.class) {
            if (pending != this) return;
            if (done || retries >= 3 || context == null) pending = null;
            else schedule(500L << retries++);
        }
    }

    private boolean send(int value) {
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
        // 服务查找本身也可能很慢。查找返回后仍需确认本次请求和当前用户。
        try {
            int confirmed = ActivityManager.getCurrentUser();
            if (confirmed < 0) return false;
            if (user != confirmed || !current()) return true;
        } catch (RuntimeException unavailable) {
            Slog.w(TAG, "TouchFeature user unavailable");
            return false;
        }
        HwParcel request = new HwParcel();
        HwParcel reply = new HwParcel();
        try {
            request.writeInterfaceToken(HAL);
            request.writeInt32(0);
            request.writeInt32(14);
            request.writeInt32(value);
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
