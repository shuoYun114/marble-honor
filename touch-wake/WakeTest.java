package com.android.server.policy;

import android.app.ActivityManager;
import android.os.HwBinder;
import android.provider.Settings.Secure;
import java.util.List;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.atomic.AtomicInteger;

// 串行队列中的写库标记排在本次读取之后、下一轮重试之前。不发送开机广播。
class WakeTest extends SerialTest {
    static void testManual(String scenario) throws Exception {
        int target = scenario.equals("disable") ? 0 : 1;
        AtomicInteger reads = new AtomicInteger();
        Secure.setting = 1 - target;
        HwBinder.service = (code, request, reply, flags) -> {
            assert code == 1 && flags == 0 && !Thread.holdsLock(MarbleTouch.class);
            assert request.values.equals(List.of(0, 14, target));
            if (HwBinder.calls == 1) {
                reply.status = -1;
                return;
            }
            sent.add(request.values.get(2));
        };
        Secure.beforeRead = () -> {
            if (reads.incrementAndGet() != 1) return;
            worker.execute(() -> {
                if (scenario.equals("unchanged")) return;
                if (scenario.equals("switch")) ActivityManager.current = 10;
                Secure.setting = target;
                if (scenario.equals("superseded")) {
                    Secure.setting = 0;
                    HwBinder.service = (code, request, reply, flags) -> sent.add(request.values.get(2));
                    apply(0);
                }
            });
        };
        MarbleTouch.manual(context, target);
        drain();
        switch (scenario) {
            case "enable":
            case "disable":
                assert Secure.setting == target;
                if (!sent.equals(List.of(target))) throw new AssertionError(
                        "Secure=" + Secure.setting + " HAL calls=" + HwBinder.calls + " accepted=" + sent);
                assertSent(target);
                assert reads.get() == 2 && HwBinder.calls == 2;
                break;
            case "unchanged":
                assertSent();
                assert reads.get() == 3 && HwBinder.calls == 1;
                break;
            case "switch":
                assertSent();
                assert reads.get() == 1 && HwBinder.calls == 1;
                break;
            case "superseded":
                assertSent(0);
                assert reads.get() == 1 && HwBinder.calls == 2;
                break;
            default: throw new AssertionError(scenario);
        }
        assert handler.queue.isEmpty();
    }

    public static void main(String[] args) throws Exception {
        var field = MarbleTouch.class.getDeclaredField("worker");
        field.setAccessible(true);
        worker = (ScheduledThreadPoolExecutor) field.get(null);
        try { testManual(args[0]); }
        finally { worker.shutdownNow(); }
    }
}
