package com.android.server.policy;

import android.app.ActivityManager;
import android.content.Context;
import android.os.Handler;
import android.os.HwBinder;
import android.os.HwParcel;
import android.provider.Settings.Secure;
import java.util.List;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;

class SerialTest {
    static final Handler handler = new Handler();
    static final Context context = new Context();
    static final List<Integer> sent = new CopyOnWriteArrayList<>();
    static final CountDownLatch started = new CountDownLatch(1), release = new CountDownLatch(1);
    static final AtomicInteger active = new AtomicInteger();
    static ScheduledThreadPoolExecutor worker;
    static boolean old;
    static void apply(int flag) { MarbleTouch.apply(context, handler, flag); }
    // 历史对照版本没有开机恢复入口。
    static void restore() throws Exception {
        MarbleTouch.class.getDeclaredMethod("restore", Context.class).invoke(null, context);
    }
    static void waitFor(CountDownLatch latch) {
        try { if (!latch.await(5, TimeUnit.SECONDS)) throw new AssertionError("超时"); }
        catch (InterruptedException e) { throw new AssertionError(e); }
    }
    static void block() { started.countDown(); waitFor(release); }
    static void flush() throws Exception {
        if (!old) worker.submit(() -> {}).get(3,TimeUnit.SECONDS);
    }
    static void assertSent(Integer... expected) throws Exception {
        flush();
        if (!sent.equals(List.of(expected))) throw new AssertionError(sent);
        assert active.get() == 0 && HwParcel.live == 0;
    }
    static void test(String scenario) throws Exception {
        HwBinder.service = (code, request, reply, flags) -> {
            assert code == 1 && flags == 0;
            assert request.values.size() == 3 && request.values.get(0) == 0 && request.values.get(1) == 14;
            assert Thread.holdsLock(MarbleTouch.class) == old;
            assert active.incrementAndGet() == 1;
            try {
                sent.add(request.values.get(2));
                if (scenario.equals("slow") && sent.size() == 1) block();
                if (scenario.equals("failure") || scenario.equals("settings") && sent.size()==1)
                    throw new Exception("模拟触控服务异常");
            } finally { active.decrementAndGet(); }
        };
        Secure.setting = 1;
        apply(-1);
        assertSent();
        switch (scenario) {
            case "boot_retry": {
                Secure.setting = -1;
                restore(); assertSent();
                assert worker.getQueue().size()==1;
                Secure.setting = 1;
                drain(); assertSent(1);
                break;
            }
            case "boot_exception": {
                var reads = new AtomicInteger();
                Secure.setting = 0;
                Secure.beforeRead = () -> { if (reads.incrementAndGet()==1) throw new IllegalStateException(); };
                restore(); drain(); assertSent(0);
                assert reads.get()==2;
                break;
            }
            case "boot_invalid": {
                var reads = new AtomicInteger();
                Secure.beforeRead = reads::incrementAndGet;
                Secure.setting = 2;
                restore(); drain(); assertSent();
                assert reads.get()==1;
                Secure.setting = -1;
                restore(); drain(); assertSent();
                assert reads.get()==5 && HwBinder.calls==0;
                break;
            }
            case "boot_switch": {
                Secure.beforeRead = () -> ActivityManager.current = 10;
                restore(); drain(); assertSent();
                assert HwBinder.calls==0;
                break;
            }
            case "boot_supersede": {
                Secure.beforeRead = SerialTest::block;
                restore(); waitFor(started);
                apply(0); release.countDown(); drain(); assertSent(0);
                break;
            }
            case "boot_pending": {
                HwBinder.beforeGet = SerialTest::block;
                // 开关下发早于写库。开机恢复不能用库中旧值撤销待下发的关闭操作。
                MarbleTouch.class.getDeclaredMethod("manual", Context.class, int.class).invoke(null, context, 0);
                waitFor(started);
                restore(); release.countDown(); drain(); assertSent(0);
                break;
            }
            case "boot_initial":
            case "boot_initial_failed": {
                ActivityManager.current = 10;
                HwBinder.beforeGet = () -> {
                    block();
                    HwBinder.beforeGet = null;
                    if (scenario.equals("boot_initial_failed")) throw new IllegalStateException();
                };
                // 非主用户启动时第一次读不到开关，saveTouchPointNodePath 回退为 0。
                apply(0);
                waitFor(started);
                Secure.setting = 1;
                restore(); release.countDown(); drain(); assertSent(1);
                break;
            }
            case "boot_user_settings":
            case "boot_user_lookup": {
                var reads = new AtomicInteger();
                int failAt = scenario.equals("boot_user_settings") ? 3 : 4;
                ActivityManager.beforeRead = () -> ActivityManager.current = reads.incrementAndGet()==failAt ? -1 : 10;
                restore(); drain(); assertSent(1);
                assert reads.get()>failAt;
                break;
            }
            case "retry_unreadable": {
                HwBinder.unavailable = true;
                apply(1); flush();
                HwBinder.unavailable = false;
                var reads = new AtomicInteger();
                Secure.beforeRead = () -> Secure.setting = reads.incrementAndGet()==1 ? -1 : 1;
                drain(); assertSent(1);
                assert reads.get()==2;
                break;
            }
            case "order": {
                Thread first = new Thread(() -> apply(1));
                ActivityManager.beforeRead = () -> { if (Thread.currentThread() == first) block(); };
                first.start(); waitFor(started);
                Secure.setting = 0;
                apply(0); assertSent(0);
                release.countDown(); first.join(3000);
                assert !first.isAlive();
                if (old) assertSent(0,1); else assertSent(0);
                break;
            }
            case "slow": {
                Thread first = new Thread(() -> apply(1));
                first.start(); waitFor(started);
                Thread second = new Thread(() -> apply(0));
                second.start(); second.join(400);
                if (old) {
                    assert second.getState() == Thread.State.BLOCKED;
                } else {
                    assert !first.isAlive() && !second.isAlive();
                    for (int i=0; i<2000; i++) apply(i%2);
                    apply(0);
                    assert worker.getQueue().size()==1;
                    assert sent.equals(List.of(1));
                }
                release.countDown(); first.join(3000); second.join(3000);
                assertSent(1,0);
                break;
            }
            case "lookup": {
                HwBinder.beforeGet = SerialTest::block;
                apply(1); waitFor(started);
                HwBinder.beforeGet = null;
                apply(0); release.countDown();
                assertSent(0);
                break;
            }
            case "switch": {
                HwBinder.beforeGet = SerialTest::block;
                apply(1); waitFor(started);
                ActivityManager.current = 10;
                release.countDown(); assertSent();
                break;
            }
            case "settings": {
                var reads = new AtomicInteger();
                Secure.beforeRead = () -> { if (reads.incrementAndGet()==1) throw new IllegalStateException(); };
                apply(1); flush();
                assert worker.getQueue().size()==1;
                drain();
                assertSent(1,1);
                assert reads.get()==2;
                break;
            }
            case "cancel": {
                HwBinder.unavailable = true;
                apply(1); flush();
                assert worker.getQueue().size()==1;
                Secure.setting = 0;
                HwBinder.unavailable = false;
                drain(); assertSent();
                break;
            }
            case "failure": {
                apply(1); flush(); drain();
                assertSent(1,1,1,1);
                assert HwBinder.calls==4;
                break;
            }
            case "supersede": {
                HwBinder.unavailable = true;
                apply(1); flush();
                HwBinder.unavailable = false;
                Secure.beforeRead = () -> { apply(0); throw new IllegalStateException(); };
                drain(); assertSent(0);
                break;
            }
            case "unknown": {
                ActivityManager.current = -1;
                apply(1); flush();
                ActivityManager.current = 10;
                Secure.setting = 0;
                drain(); assertSent();
                break;
            }
            default: throw new AssertionError(scenario);
        }
        assert handler.queue.isEmpty();
    }
    static void drain() throws Exception {
        // 等待实际的 0.5、1、2 秒重试，在同一个执行器上插入标记保证前面的任务确实结束。
        long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(7);
        while (true) {
            if (System.nanoTime() > deadline) throw new AssertionError("未结束");
            if (worker.getQueue().isEmpty()) {
                flush();
                if (worker.getQueue().isEmpty() && worker.getActiveCount()==0) return;
            }
            Thread.sleep(10);
        }
    }
    public static void main(String[] args) throws Exception {
        old = args[0].equals("old");
        if (!old) {
            var field = MarbleTouch.class.getDeclaredField("worker");
            field.setAccessible(true);
            worker=(ScheduledThreadPoolExecutor)field.get(null);
        }
        try { test(args[1]); }
        finally { release.countDown(); if (worker != null) worker.shutdownNow(); }
    }
}
