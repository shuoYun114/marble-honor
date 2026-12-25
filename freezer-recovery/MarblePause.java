package com.android.server.am;

import android.app.IApplicationThread;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.RemoteCallback;
import android.os.RemoteException;
import java.util.concurrent.atomic.AtomicBoolean;

// 每次独立申请一次暂停。暂停期限与结果转发分离，迟到的正常结果仍可送达。
final class MarblePause implements RemoteCallback.OnResultListener, IBinder.DeathRecipient, Runnable {
    private final CachedAppOptimizer optimizer;
    private final RemoteCallback callback;
    private final IApplicationThread thread;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final AtomicBoolean active = new AtomicBoolean();
    private final AtomicBoolean delivered = new AtomicBoolean();
    private volatile IBinder binder;

    MarblePause(CachedAppOptimizer optimizer, RemoteCallback callback, IApplicationThread thread) {
        this.optimizer = optimizer;
        this.callback = callback;
        this.thread = thread;
    }

    // 仅在进程锁外调用。先安排超时，之后注册死亡通知，注册途中退出也要清理。
    void begin() {
        if (!optimizer.enableFreezer(false)) return;
        active.set(true);
        try {
            if (!handler.postDelayed(this, 300000L)) {
                run();
                return;
            }
            IBinder target = thread.asBinder();
            if (target == null) return;
            target.linkToDeath(this, 0);
            binder = target;
            if (!active.get()) unlink();
        } catch (RemoteException dead) {
            // 仍走原厂派发和异常转换，不伪造结果。
            run();
        } catch (RuntimeException | Error error) {
            run();
            throw error;
        }
    }

    private void unlink() {
        IBinder target = binder;
        if (target != null) {
            binder = null;
            try {
                target.unlinkToDeath(this, 0);
            } catch (java.util.NoSuchElementException alreadyRemoved) {
                // 目标退出与主动注销可能同时发生。
            }
        }
    }

    @Override public void binderDied() {
        if (!handler.post(this)) run();
    }

    @Override public void run() {
        if (!active.compareAndSet(true, false)) return;
        try {
            handler.removeCallbacks(this);
            unlink();
        } finally {
            optimizer.enableFreezer(true);
        }
    }

    @Override public void onResult(Bundle result) {
        if (!delivered.compareAndSet(false, true)) return;
        try {
            if (callback != null) callback.sendResult(result);
        } finally {
            run();
        }
    }
}
