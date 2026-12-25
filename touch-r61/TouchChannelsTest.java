package com.android.server.policy;

import android.app.ActivityManager;
import android.content.Context;
import android.os.HwBinder;
import android.os.HwParcel;
import android.os.PowerManager;
import android.provider.Settings.Secure;
import android.system.Os;
import android.util.Slog;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

class TouchChannelsTest extends SerialTest {
    static void testChannels(Path node, String scenario) throws Exception {
        var events = new ArrayList<String>();
        int[] last = {-1};
        int[] writes = {0};
        HwBinder.service = (code, request, reply, flags) -> {
            assert flags == 0 && !Thread.holdsLock(MarbleTouch.class);
            assert request.token.equals("vendor.xiaomi.hw.touchfeature" + "@1.0::ITouchFeature");
            if (code == 1) {
                int value = request.values.get(2);
                assert request.values.equals(List.of(0, 14, value));
                events.add("写" + value);
                last[0] = value;
                writes[0]++;
                if (scenario.equals("order") && writes[0] == 1) block();
                if (scenario.equals("hal_failure") && writes[0] == 1) throw new Exception("模拟 HAL 故障");
            } else {
                assert code == 2 && request.values.equals(List.of(0, 14));
                events.add("读" + last[0]);
                reply.status = scenario.equals("hal_readback") && writes[0] == 1
                        ? 1 - last[0] : last[0];
            }
        };
        Secure.setting = 1;
        apply(1);
        if (scenario.equals("order")) {
            waitFor(started);
            apply(1);
            Secure.setting = 0;
            apply(0);
            release.countDown();
            drain();
            assert events.equals(List.of("写1", "读1", "写0", "读0")) : events;
            assert Files.readString(node).equals("0");
        } else {
            flush();
            if (events.isEmpty()) throw new AssertionError("节点写入后跳过 HAL");
            switch (scenario) {
                case "both":
                    drain();
                    assert events.equals(List.of("写1", "读1")) : events;
                    assert Files.readString(node).equals("1");
                    break;
                case "hal_failure":
                    drain();
                    assert events.equals(List.of("写1", "写1", "读1")) : events;
                    break;
                case "hal_readback":
                    drain();
                    assert events.equals(List.of("写1", "读1", "写1", "读1")) : events;
                    break;
                case "node_failure":
                case "node_readback":
                    // 第一次节点失败时 HAL 仍执行。把故障节点替换为可读写节点后应自动收敛。
                    assert events.equals(List.of("写1", "读1")) : events;
                    Files.delete(node);
                    Files.writeString(node, "0");
                    drain();
                    assert events.equals(List.of("写1", "读1", "写1", "读1")) : events;
                    assert Files.readString(node).equals("1");
                    break;
                default:
                    throw new AssertionError(scenario);
            }
        }
        assert HwParcel.live == 0;
        assert worker.getQueue().isEmpty();
    }

    static void signal(int flags, int calls) throws Exception {
        Os.signals.add((short) flags);
        assert Os.waiting.tryAcquire(3, TimeUnit.SECONDS) : "监听未恢复";
        assert EasyWakeUpManager.calls == calls && PowerManager.held == 0;
    }

    static void testLunaris(Path node) throws Exception {
        Path state = node.resolveSibling("gesture_double_tap_state");
        Files.writeString(state, "1\n");
        var reads = new ArrayList<Integer>();
        HwBinder.service = (code, request, reply, flags) -> {
            assert code == 2 && request.values.equals(List.of(0, 14)) : "误写单击";
            reply.status = reads.isEmpty() ? 0 : -22;
            reads.add(reply.status);
        };
        Secure.setting = 1;
        restore();
        drain();
        assert Files.readString(node).equals("1") && Secure.power == 1 && Secure.owner == 0;
        assert reads.equals(List.of(0)) : reads;
        assert Slog.messages.stream().anyMatch(m -> m.contains("HAL=仅读 getModeCurValue(0,14)=0 电源设置=确认"));
        assert Os.waiting.tryAcquire(3, TimeUnit.SECONDS);
        assert EasyWakeUpManager.calls == 0 : "重放了旧通知";
        signal(-4, 0);
        Files.writeString(state, "0\n");
        signal(2, 0);
        Files.writeString(state, "1\n");
        signal(10, 1);
        PowerManager.interactive = true;
        signal(2, 1);
        PowerManager.interactive = false;
        ActivityManager.current = 10;
        signal(2, 1);
        ActivityManager.current = 0;
        Secure.beforeRead = () -> ActivityManager.current = 10;
        signal(2, 1);
        Secure.beforeRead = null;
        ActivityManager.current = 0;
        Secure.setting = 0;
        signal(2, 1);
        apply(0);
        drain();
        assert reads.equals(List.of(0, -22)) && Secure.power == 0 && Files.readString(node).equals("0");
        assert Slog.messages.stream().anyMatch(m -> m.contains("getModeCurValue(0,14)=-22"));
        Secure.setting = 1;
        signal(2, 1);
        // 离线仍由驱动通知唤醒。电源设置写入失败走原有重试，重复下发不增开线程。
        HwBinder.unavailable = true;
        ActivityManager.current = 10;
        Secure.reject = true;
        apply(1);
        flush();
        assert Secure.power == 0 && Secure.writes == 3 && worker.getQueue().size() == 1;
        Secure.reject = false;
        drain();
        assert Secure.power == 1 && Secure.writes == 4 && Secure.owner == 10;
        assert reads.size() == 2 && Files.readString(node).equals("1");
        EasyWakeUpManager.fail = true;
        signal(2, 2);
        EasyWakeUpManager.fail = false;
        signal(2, 3);
        assert HwParcel.live == 0 && Os.waiting.availablePermits() == 0;
        var field = MarbleTouch.class.getDeclaredField("listener");
        field.setAccessible(true);
        Thread first = (Thread) field.get(null);
        // 开关开启状态下监听收到 POLLERR 异常退出：关闭旧 fd 并按有限退避自动恢复新监听，且恢复后仍可唤醒。
        Os.signals.add((short) 8);
        first.join(2000);
        assert !first.isAlive();
        assert Os.waiting.tryAcquire(3, TimeUnit.SECONDS) : "异常退出后未自动恢复监听";
        Thread recovered = (Thread) field.get(null);
        assert recovered != null && recovered != first && recovered.isAlive() && Os.opened.valid();
        Files.writeString(state, "1\n");
        signal(2, 4);
        // 连续异常退出超过上限（3 次）时停止自动恢复，避免永久轮询；关闭开关时退出也不恢复。
        Thread current = recovered;
        for (int i = 0; i < 3; i++) {
            Os.signals.add((short) 8);
            current.join(2000);
            assert !current.isAlive();
            assert Os.waiting.tryAcquire(5, TimeUnit.SECONDS) : "第 " + (i + 1) + " 次恢复失败";
            current = (Thread) field.get(null);
            assert current != null && current.isAlive();
        }
        Os.signals.add((short) 8);
        current.join(2000);
        assert !current.isAlive() && !Os.opened.valid();
        assert !Os.waiting.tryAcquire(700, TimeUnit.MILLISECONDS) : "超过恢复上限后仍持续轮询";
        assert Slog.messages.stream().anyMatch(m -> m.contains("恢复次数已达上限"));
        // 重新手动开关必须真正重置恢复预算（在无健康事件前提下再次 POLLERR 仍能恢复），且关闭后退出不恢复。
        MarbleTouch.manual(new Context(), 1);
        drain();
        assert Os.waiting.tryAcquire(3, TimeUnit.SECONDS);
        Thread reopened = (Thread) field.get(null);
        assert reopened != null && reopened.isAlive();
        Os.signals.add((short) 8);
        reopened.join(2000);
        assert !reopened.isAlive();
        assert Os.waiting.tryAcquire(3, TimeUnit.SECONDS) : "手动重开未重置监听恢复预算";
        Thread afterReset = (Thread) field.get(null);
        assert afterReset != null && afterReset != reopened && afterReset.isAlive();
        Secure.setting = 0;
        apply(0);
        drain();
        Os.signals.add((short) 8);
        afterReset.join(2000);
        assert !afterReset.isAlive() && !Os.opened.valid();
        assert !Os.waiting.tryAcquire(700, TimeUnit.MILLISECONDS) : "开关关闭后误恢复监听";
    }

    // P1-N01 回归：开机补读晚于手动任务完成（含 POLLERR 发生在补读到达之前/之后两种顺序），
    // resolveBoot() 清空 pending 时必须立刻消费挂起的监听恢复，绝不滞留。
    static void testBootResolveRecovery(Path node) throws Exception {
        Path state = node.resolveSibling("gesture_double_tap_state");
        Files.writeString(state, "0\n");
        var listenerField = MarbleTouch.class.getDeclaredField("listener");
        listenerField.setAccessible(true);
        Secure.setting = 1;
        ActivityManager.current = 0;

        for (boolean errBeforeRestore : new boolean[]{false, true}) {
            var halEntered = new CountDownLatch(1);
            var halRelease = new CountDownLatch(1);
            var restoreEntered = new CountDownLatch(1);
            var restoreRelease = new CountDownLatch(1);
            var restoreRef = new Thread[1];

            HwBinder.service = (code, request, reply, flags) -> {
                assert code == 2 && request.values.equals(List.of(0, 14));
                reply.status = 0;
                if (halEntered.getCount() > 0) {
                    halEntered.countDown();
                    assert halRelease.await(5, TimeUnit.SECONDS);
                }
            };
            ActivityManager.beforeRead = () -> {
                if (Thread.currentThread() == restoreRef[0]) {
                    restoreEntered.countDown();
                    try {
                        assert restoreRelease.await(5, TimeUnit.SECONDS);
                    } catch (InterruptedException e) {
                        throw new AssertionError(e);
                    }
                }
            };

            MarbleTouch.manual(new Context(), 1);
            assert halEntered.await(3, TimeUnit.SECONDS) : "手动任务未进入 HAL 阶段";
            assert Os.waiting.tryAcquire(3, TimeUnit.SECONDS) : "首次监听未启动";
            Thread first = (Thread) listenerField.get(null);
            assert first != null && first.isAlive();

            if (errBeforeRestore) {
                Os.signals.add((short) 8);
                first.join(2000);
                assert !first.isAlive() && listenerField.get(null) == null;
            }

            Thread restoreThread = new Thread(() -> MarbleTouch.restore(new Context()), "boot-restore");
            restoreRef[0] = restoreThread;
            restoreThread.start();
            assert restoreEntered.await(3, TimeUnit.SECONDS) : "补读未阻塞在 getCurrentUser";

            if (!errBeforeRestore) {
                Os.signals.add((short) 8);
                first.join(2000);
                assert !first.isAlive() && listenerField.get(null) == null;
            }

            // 手动任务先完成，但 boot.ready 尚未为真；随后放行补读在 submit() 中 resolveBoot() 清空 pending。
            halRelease.countDown();
            flush();
            restoreRelease.countDown();
            restoreThread.join(2000);
            ActivityManager.beforeRead = null;

            assert Os.waiting.tryAcquire(3, TimeUnit.SECONDS)
                    : "补读晚完成导致监听恢复滞留 (errBeforeRestore=" + errBeforeRestore + ")";
            Thread recovered = (Thread) listenerField.get(null);
            assert recovered != null && recovered != first && recovered.isAlive();
            assert Files.readString(node).equals("1") && Secure.power == 1;
            Files.writeString(state, "1\n");
            int beforeCalls = EasyWakeUpManager.calls;
            signal(2, beforeCalls + 1);

            // 清理监听，为下一轮顺序做准备。
            Secure.setting = 0;
            apply(0);
            drain();
            Os.signals.add((short) 8);
            recovered.join(2000);
            assert !recovered.isAlive();
            Secure.setting = 1;
        }
    }

    // P1-N02 + P1-T01 + P1-T02 回归：
    // 1) manual(1) 早于写库开启硬件后，先收到一次手势事件（Secure 仍为 0）不得误清未确认写库标记；
    // 2) 监听退出使恢复任务入队后，再收到同用户开机 restore() 也不得取消恢复或反向写 0；
    // 3) 恢复读取旧值 0 时保持硬件开启等待，写库落盘为 1 后自动重建监听并可唤醒。
    static void testManualUnconfirmedRecovery(Path node) throws Exception {
        Path state = node.resolveSibling("gesture_double_tap_state");
        Files.writeString(state, "0\n");
        var listenerField = MarbleTouch.class.getDeclaredField("listener");
        listenerField.setAccessible(true);
        HwBinder.service = (code, request, reply, flags) -> {
            assert code == 2;
            reply.status = 0;
        };
        Secure.setting = 0;
        Secure.power = 0;
        ActivityManager.current = 0;

        MarbleTouch.manual(new Context(), 1);
        drain();
        assert Files.readString(node).equals("1") && Secure.power == 1;
        assert Os.waiting.tryAcquire(3, TimeUnit.SECONDS);
        Thread first = (Thread) listenerField.get(null);
        assert first != null && first.isAlive();

        // P1-T02：Secure 尚未写库为 1 时先到达手势事件，不应提前清除 unconfirmedManual。
        Files.writeString(state, "1\n");
        signal(2, 0);

        var reads = new AtomicInteger();
        Secure.beforeRead = () -> {
            int count = reads.incrementAndGet();
            // 前两次恢复读设置仍处于未写库状态，此时绝不可反向写 0 关掉硬件。
            assert Secure.power == 1 : "恢复期间误将电源设置写回 0";
            try {
                assert Files.readString(node).equals("1") : "恢复期间误将手势节点写回 0";
            } catch (Exception e) {
                throw new AssertionError(e);
            }
            if (count == 2) {
                Secure.setting = 1;
            }
        };
        Os.signals.add((short) 8);
        first.join(2000);
        assert !first.isAlive();
        // P1-T01：未确认手动恢复任务已入队后收到同用户开机补读，不得取消恢复或反向关闭双击。
        MarbleTouch.restore(new Context());

        assert Os.waiting.tryAcquire(5, TimeUnit.SECONDS) : "写库落盘后未恢复监听";
        drain();
        Secure.beforeRead = null;
        assert reads.get() >= 2 : "未经历旧值等待重试";
        assert Files.readString(node).equals("1") && Secure.power == 1;
        Thread recovered = (Thread) listenerField.get(null);
        assert recovered != null && recovered != first && recovered.isAlive();
        Files.writeString(state, "1\n");
        signal(2, 1);

        // 清理上一个监听，干净进入场景 4。
        Secure.setting = 0;
        apply(0);
        drain();
        Os.signals.add((short) 8);
        recovered.join(2000);
        assert !recovered.isAlive();

        // 场景 4（P1-F01）：手动开启完成（pending==null）且监听仍存活、设置尚未落盘时，
        // 同用户开机 restore() 读到旧值 0 不得反向关闭硬件，落盘 1 后确认保持开启。
        Secure.reject = false;
        Secure.setting = 0;
        Secure.power = 0;
        ActivityManager.current = 0;
        MarbleTouch.manual(new Context(), 1);
        drain();
        assert Files.readString(node).equals("1") && Secure.power == 1;
        assert Os.waiting.tryAcquire(3, TimeUnit.SECONDS);
        Thread live = (Thread) listenerField.get(null);
        assert live != null && live.isAlive();
        var liveReads = new AtomicInteger();
        Secure.beforeRead = () -> {
            try {
                assert Files.readString(node).equals("1") : "监听存活时同用户补读误关手势节点";
            } catch (Exception e) {
                throw new AssertionError(e);
            }
            assert Secure.power == 1 : "监听存活时同用户补读误关电源设置";
            if (liveReads.incrementAndGet() == 2) Secure.setting = 1;
        };
        restore();
        drain();
        Secure.beforeRead = null;
        assert liveReads.get() >= 2 && Files.readString(node).equals("1") && Secure.power == 1;
        assert listenerField.get(null) == live && live.isAlive();

        // 场景 5（P1-F02）：跨用户复用同一监听对象时，用户 0 的迟到事件不得清除用户 10 的未确认标记或误分发。
        Secure.setting = 1;
        var pausedInDispatch = new CountDownLatch(1);
        var resumeOldEvent = new CountDownLatch(1);
        var firstDispatchRead = new AtomicInteger();
        Secure.beforeRead = () -> {
            if (Thread.currentThread() == live && firstDispatchRead.incrementAndGet() == 1) {
                pausedInDispatch.countDown();
                try {
                    assert resumeOldEvent.await(5, TimeUnit.SECONDS);
                } catch (InterruptedException e) {
                    throw new AssertionError(e);
                }
            }
        };
        Files.writeString(state, "1\n");
        Os.signals.add((short) 2);
        assert pausedInDispatch.await(3, TimeUnit.SECONDS) : "旧事件未进入 dispatch";
        Secure.beforeRead = null;
        int callsBefore = EasyWakeUpManager.calls;
        // 切至用户 10 并手动开启（未落盘），复用同一个 live 监听对象。
        ActivityManager.current = 10;
        Secure.setting = 0;
        MarbleTouch.manual(new Context(), 1);
        drain();
        assert listenerField.get(null) == live && live.isAlive();
        // 放行旧事件（即使旧线程继续走到 confirmListenerSetting，也必须因 owner 0 != 10 被拦截）。
        resumeOldEvent.countDown();
        assert Os.waiting.tryAcquire(3, TimeUnit.SECONDS);
        assert EasyWakeUpManager.calls == callsBefore : "跨用户旧事件误分发策略";
        var unconfirmedField = live.getClass().getDeclaredField("unconfirmedManual");
        unconfirmedField.setAccessible(true);
        assert Boolean.TRUE.equals(unconfirmedField.get(live)) : "跨用户旧事件误清了新用户未确认标记";
        // 验证用户 10 的未确认恢复仍生效（落盘为 1 后重建监听）。
        var u10Reads = new AtomicInteger();
        Secure.beforeRead = () -> {
            if (u10Reads.incrementAndGet() == 2) Secure.setting = 1;
        };
        Os.signals.add((short) 8);
        live.join(2000);
        assert Os.waiting.tryAcquire(5, TimeUnit.SECONDS) : "用户 10 监听未恢复";
        drain();
        Secure.beforeRead = null;

        // 场景 6（P2-F01）：跨用户补读接管未确认恢复任务时，新用户必须重置监听恢复预算并拥有完整 3 次机会。
        Thread u10Cur = (Thread) listenerField.get(null);
        ActivityManager.current = 0;
        Secure.setting = 0;
        MarbleTouch.manual(new Context(), 1);
        drain();
        Os.signals.add((short) 8);
        u10Cur.join(2000);
        // 此时用户 0 的未确认恢复已入队（listenerRecoveries == 1）；切到用户 10 发起补读。
        ActivityManager.current = 10;
        Secure.setting = 1;
        restore();
        drain();
        var recField = MarbleTouch.class.getDeclaredField("listenerRecoveries");
        recField.setAccessible(true);
        assert ((Integer) recField.get(null)) == 0 : "跨用户补读未重置监听恢复预算: " + recField.get(null);
    }

    // P1-N03 + P1-T03 + P1-F03 + P2-T01 回归：
    // 1) 初始无监听：Secure.reject=true 叠加每次监听退出，严格封顶 4 次（1 首次 + 3 恢复）；
    // 2) 复用已有监听：Secure.reject=true 叠加监听退出，同样严格封顶 4 次（1 复用 + 3 重建），不突破到 5 次；
    // 3) 监听存活纯电源重试：4 次电源写入仅查询 1 次 HwBinder.getService()，零冗余 HAL 查询。
    static void testRejectAndPollErrBudget(Path node) throws Exception {
        Path state = node.resolveSibling("gesture_double_tap_state");
        Files.writeString(state, "0\n");
        var listenerField = MarbleTouch.class.getDeclaredField("listener");
        listenerField.setAccessible(true);
        var halReads = new AtomicInteger();
        HwBinder.service = (code, request, reply, flags) -> {
            assert code == 2;
            halReads.incrementAndGet();
            reply.status = 0;
        };
        Secure.setting = 1;
        Secure.reject = true;
        ActivityManager.current = 0;

        // 场景 1：初始无监听 + 电源设置持续失败 + 每次新监听立即 POLLERR
        apply(1);
        int created = 0;
        while (Os.waiting.tryAcquire(3, TimeUnit.SECONDS)) {
            created++;
            assert created <= 4 : "监听恢复预算被 retries 叠加突破: " + created;
            Thread cur = (Thread) listenerField.get(null);
            assert cur != null && cur.isAlive();
            Os.signals.add((short) 8);
            cur.join(2000);
            assert !cur.isAlive();
        }
        drain();
        assert created == 4 : "预期 1 首次 + 3 恢复 = 4 次监听创建，实际 " + created;
        assert halReads.get() == 4 : "预期硬件下发 4 次，实际 " + halReads.get();
        assert listenerField.get(null) == null && !Os.opened.valid();
        assert Slog.messages.stream().anyMatch(m -> m.contains("恢复次数已达上限"));

        // 场景 2（P1-T03 + P1-F03）：已有存活监听被复用后（含节点写入窗口内退出）遭遇电源失败 + 监听连续退出，
        // 总硬件下发仍严格封顶 4 次。
        Secure.reject = false;
        apply(1);
        drain();
        assert Os.waiting.tryAcquire(3, TimeUnit.SECONDS);
        Thread existing = (Thread) listenerField.get(null);
        assert existing != null && existing.isAlive();
        halReads.set(0);
        Secure.reject = true;
        apply(1);
        flush();
        assert halReads.get() == 1 : "复用监听首次硬件下发异常: " + halReads.get();
        Os.signals.add((short) 8);
        existing.join(2000);
        assert !existing.isAlive();
        int rebuilt = 0;
        while (Os.waiting.tryAcquire(3, TimeUnit.SECONDS)) {
            rebuilt++;
            assert rebuilt <= 3 : "复用监听场景重建次数突破上限: " + rebuilt;
            Thread cur = (Thread) listenerField.get(null);
            assert cur != null && cur.isAlive();
            Os.signals.add((short) 8);
            cur.join(2000);
            assert !cur.isAlive();
        }
        drain();
        assert rebuilt == 3 : "预期复用后最多重建 3 次，实际 " + rebuilt;
        assert halReads.get() == 4 : "复用监听场景总硬件下发应为 4，实际 " + halReads.get();
        assert listenerField.get(null) == null && !Os.opened.valid();

        // 场景 3（P2-T01）：监听保持存活，纯电源设置失败重试 4 次只查询 1 次 HAL 服务。
        Secure.reject = false;
        apply(1);
        drain();
        assert Os.waiting.tryAcquire(3, TimeUnit.SECONDS);
        int binderBefore = HwBinder.calls;
        int writesBefore = Secure.writes;
        halReads.set(0);
        Secure.reject = true;
        apply(1);
        drain();
        assert Secure.writes - writesBefore == 4 : "电源设置重试次数不符: " + (Secure.writes - writesBefore);
        assert HwBinder.calls - binderBefore == 1 : "纯电源重试重复查询 HAL: " + (HwBinder.calls - binderBefore);
        assert halReads.get() == 1 : "纯电源重试重复执行 HAL 事务: " + halReads.get();
    }

    public static void main(String[] args) throws Exception {
        var field = MarbleTouch.class.getDeclaredField("worker");
        field.setAccessible(true);
        worker = (ScheduledThreadPoolExecutor) field.get(null);
        try {
            switch (args[1]) {
                case "lunaris":
                    testLunaris(Path.of(args[0]));
                    break;
                case "boot_recovery":
                    testBootResolveRecovery(Path.of(args[0]));
                    break;
                case "manual_unconfirmed":
                    testManualUnconfirmedRecovery(Path.of(args[0]));
                    break;
                case "reject_budget":
                    testRejectAndPollErrBudget(Path.of(args[0]));
                    break;
                default:
                    testChannels(Path.of(args[0]), args[1]);
                    break;
            }
        } finally {
            ActivityManager.beforeRead = null;
            Secure.beforeRead = null;
            Os.signals.add((short) 8);
            release.countDown();
            worker.shutdownNow();
        }
    }
}
