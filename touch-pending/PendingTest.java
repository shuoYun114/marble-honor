package com.android.server.policy;

import android.app.ActivityManager;
import android.os.HwBinder;
import android.provider.Settings.Secure;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ScheduledThreadPoolExecutor;

// 使用 SerialTest 的线程屏障和同一套 Android 桩，所有版本都按相同的正确结果断言。
class PendingTest extends SerialTest {
    static void manual(int value) { MarbleTouch.manual(context, value); }

    static void replay(String scenario) throws Exception {
        HwBinder.service = (code, request, reply, flags) -> {
            assert !Thread.holdsLock(MarbleTouch.class);
            assert request.values.subList(0, 2).equals(List.of(0, 14));
            sent.add(request.values.get(2));
            if (scenario.equals("transact") && sent.size() == 1) block();
            if (scenario.equals("retry_inflight") && sent.size() == 2) block();
            if (scenario.startsWith("budget_") || scenario.equals("retry_inflight")) reply.status = 1;
        };
        Secure.setting = 1;
        switch (scenario) {
            case "lookup":
            case "transact":
            case "supersede":
            case "switch_again":
            case "switch_back":
            case "observer":
                if (!scenario.equals("transact")) HwBinder.beforeGet = PendingTest::block;
                manual(0);
                waitFor(started);
                ActivityManager.current = 10;
                restore();
                if (scenario.equals("supersede")) manual(0);
                if (scenario.equals("switch_again")) ActivityManager.current = 11;
                if (scenario.equals("switch_back")) ActivityManager.current = 0;
                if (scenario.equals("observer")) apply(0);
                release.countDown();
                drain();
                if (scenario.equals("transact")) assertSent(0, 1);
                else if (scenario.equals("supersede") || scenario.equals("observer")) assertSent(0);
                else if (scenario.startsWith("switch_")) assertSent();
                else assertSent(1);
                break;
            case "restore_slow":
            case "restore_superseded": {
                CountDownLatch resume = new CountDownLatch(1);
                worker.execute(() -> waitFor(resume));
                manual(0);
                ActivityManager.current = 10;
                Thread boot = new Thread(() -> {
                    MarbleTouch.restore(context);
                    // 基线丢弃补读时并不会查用户，也必须能继续检查最终下发。
                    started.countDown();
                });
                ActivityManager.afterRead = () -> { if (Thread.currentThread() == boot) block(); };
                boot.start();
                waitFor(started);
                resume.countDown();
                flush();
                if (scenario.equals("restore_superseded")) manual(0);
                release.countDown();
                boot.join(3000);
                assert !boot.isAlive();
                drain();
                assertSent(scenario.equals("restore_slow") ? 1 : 0);
                break;
            }
            case "unknown":
                worker.execute(PendingTest::block);
                waitFor(started);
                ActivityManager.current = -1;
                manual(0);
                ActivityManager.current = 10;
                restore();
                release.countDown();
                drain();
                assertSent(1);
                break;
            case "owner_lookup":
            case "owner_same": {
                Thread first = new Thread(() -> manual(0));
                ActivityManager.afterRead = () -> { if (Thread.currentThread() == first) block(); };
                first.start();
                waitFor(started);
                if (scenario.equals("owner_lookup")) ActivityManager.current = 10;
                restore();
                release.countDown();
                first.join(3000);
                assert !first.isAlive();
                drain();
                assertSent(scenario.equals("owner_lookup") ? 1 : 0);
                break;
            }
            case "budget_late_same":
            case "budget_late_switch": {
                Secure.setting = 0;
                manual(0);
                flush();
                boolean switched = scenario.equals("budget_late_switch");
                if (switched) {
                    ActivityManager.current = 10;
                    Secure.setting = 1;
                }
                Thread boot = new Thread(() -> MarbleTouch.restore(context));
                ActivityManager.afterRead = () -> { if (Thread.currentThread() == boot) block(); };
                boot.start();
                waitFor(started);
                // 等第一轮重试结束，再返回补读取得的用户。
                drain();
                release.countDown();
                boot.join(3000);
                assert !boot.isAlive();
                drain();
                if (switched) assertSent(0, 1, 1, 1, 1);
                else assertSent(0, 0, 0, 0);
                break;
            }
            case "retry_inflight":
            case "budget_same":
            case "budget_switch":
                Secure.setting = 0;
                manual(0);
                flush();
                if (scenario.equals("retry_inflight")) waitFor(started);
                if (scenario.equals("budget_switch")) {
                    ActivityManager.current = 10;
                    Secure.setting = 1;
                }
                restore();
                release.countDown();
                drain();
                // 新用户有独立的三次重试。同一用户的一轮失败不得因补读多重试。
                if (scenario.equals("budget_switch")) assertSent(0, 1, 1, 1, 1);
                else assertSent(0, 0, 0, 0);
                break;
            case "retry":
            case "retry_changed":
            case "retry_active":
                HwBinder.unavailable = true;
                manual(0);
                flush();
                assert worker.getQueue().size() == 1;
                HwBinder.unavailable = false;
                if (scenario.equals("retry_active")) {
                    Secure.setting = 0;
                    HwBinder.beforeGet = PendingTest::block;
                    waitFor(started);
                    Secure.setting = 1;
                }
                restore();
                release.countDown();
                flush();
                // 在原 500 毫秒重试到期前写库。开机补读不能抢先下发旧值并撤销重试。
                if (scenario.equals("retry")) Secure.setting = 0;
                drain();
                assertSent(scenario.equals("retry") ? 0 : 1);
                break;
            default: throw new AssertionError(scenario);
        }
        assert handler.queue.isEmpty();
    }

    public static void main(String[] args) throws Exception {
        var field = MarbleTouch.class.getDeclaredField("worker");
        field.setAccessible(true);
        worker = (ScheduledThreadPoolExecutor) field.get(null);
        try { replay(args[0]); }
        finally { release.countDown(); worker.shutdownNow(); }
    }
}
