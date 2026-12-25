package com.android.server.policy;

import android.app.ActivityManager;
import android.content.Context;
import android.os.Handler;
import android.os.HwBinder;
import android.os.HwParcel;
import android.os.IHwBinder;
import android.os.PowerManager;
import android.provider.Settings;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructPollfd;
import android.view.KeyEvent;
import android.util.Slog;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.file.Files;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

// 原有调用方负责权限、设置持久化、自动关闭和切换用户时的同步。
final class MarbleTouch implements Runnable {
    static final String TAG = "EasyWakeUpManager";
    private static final String HAL = "vendor.xiaomi.hw.touchfeature\u00401.0::ITouchFeature";
    // 单线程保持下发顺序，触控 HAL 阻塞时只保留最后一个等待请求。空闲时回收线程。
    private static final ScheduledThreadPoolExecutor worker = new ScheduledThreadPoolExecutor(1);
    static {
        worker.setRemoveOnCancelPolicy(true);
        worker.setKeepAliveTime(30, TimeUnit.SECONDS);
        worker.allowCoreThreadTimeOut(true);
    }
    private static MarbleTouch pending;
    private static MarbleTap listener;
    private static int listenerRecoveries;
    private static Context recoverContext;
    private static int recoverUser = -1;
    private static boolean recoverUnconfirmedManual;
    private static int recoveryEpoch;
    private final Context context;
    private final int enabled;
    private final boolean manual;
    private final boolean recovery;
    private final int epoch;
    private static final int RESTORE = -1;
    private volatile int user;
    private static final int MAX_RETRIES = 3;
    private int retries;
    private volatile boolean settingConfirmed;
    private int syncedNodeValue = -1;
    private boolean listenerCreated;
    private ScheduledFuture<?> future;
    // 与手动请求一起被新操作取代。补读与首次下发的用户查询可能以任意顺序返回。
    private MarbleTouch boot;
    private boolean ready;
    private boolean finished;
    private int sentUser = -1;

    private MarbleTouch(Context context, int enabled, boolean manual, boolean recovery, int epoch) {
        this.manual = manual;
        this.recovery = recovery;
        this.epoch = epoch;
        this.context = context;
        this.enabled = enabled;
    }

    static void apply(Context context, Handler handler, int flags) {
        if (flags < 0) return;
        submit(new MarbleTouch(context, flags & 1, false, false, 0));
    }

    // 仅由 setEasyWakeUpFlag 通过原权限检查后调用。初始化和设置观察器仍走 apply。
    static void manual(Context context, int flags) {
        if (flags >= 0) submit(new MarbleTouch(context, flags & 1, true, false, 0));
    }

    // 开机广播只发起恢复。读设置及其异常处理由串行任务完成，不使用 Intent 附带的值。
    static void restore(Context context) {
        if (context != null) submit(new MarbleTouch(context, RESTORE, false, false, 0));
    }

    // 监听线程异常退出后，按有限退避次数重新核对当前用户和开关状态，确认开启时恢复监听。
    static void onListenerExit(MarbleTap exited, Context context) {
        synchronized (MarbleTouch.class) {
            if (listener != exited) return;
            listener = null;
            if (context == null || exited.user < 0) return;
            recoverContext = context;
            recoverUser = exited.user;
            recoverUnconfirmedManual = exited.unconfirmedManual;
            takePendingRecoveryLocked();
        }
    }

    // 持类锁调用。返回下一次自动恢复的退避毫秒数；达到上限返回 -1。
    private static long nextRecoveryDelayLocked() {
        if (listenerRecoveries >= MAX_RETRIES) {
            Slog.w(TAG, "双击亮屏事件监听恢复次数已达上限");
            return -1;
        }
        listenerRecoveries++;
        return 500L << (listenerRecoveries - 1);
    }

    // 持类锁调用。统一在 pending 变为空闲时消费挂起的监听恢复，避免任何路径滞留恢复请求。
    private static void takePendingRecoveryLocked() {
        if (pending != null || listener != null || recoverContext == null) return;
        Context ctx = recoverContext;
        int owner = recoverUser;
        boolean unconfirmed = recoverUnconfirmedManual;
        recoverContext = null;
        recoverUser = -1;
        recoverUnconfirmedManual = false;
        long delay = nextRecoveryDelayLocked();
        if (delay < 0) return;
        MarbleTouch task = new MarbleTouch(ctx, 1, unconfirmed, true, recoveryEpoch);
        task.user = owner;
        task.ready = true;
        pending = task;
        task.schedule(delay);
    }

    static void markListenerHealthy() {
        synchronized (MarbleTouch.class) {
            listenerRecoveries = 0;
        }
    }

    // 仅在类锁内确认监听对象与原属用户均未变化且设置已持久化为 1 后，才清除未确认标记并放行分发。
    static boolean confirmListenerSetting(MarbleTap confirmed, int owner) {
        synchronized (MarbleTouch.class) {
            if (listener != confirmed || confirmed.user != owner) return false;
            confirmed.unconfirmedManual = false;
            return true;
        }
    }

    // 供同用户开机补读判断当前是否存在尚未确认写库的手动开启，避免反向写 0 关闭硬件。
    private static boolean hasUnconfirmedManual(int now) {
        synchronized (MarbleTouch.class) {
            return (listener != null && listener.isAlive()
                    && listener.user == now && listener.unconfirmedManual)
                    || (recoverContext != null && recoverUser == now && recoverUnconfirmedManual);
        }
    }

    private static void submit(MarbleTouch request) {
        // 先占据最新请求的位置。读取用户期间若又来了新请求，当前请求自行退出。
        synchronized (MarbleTouch.class) {
            if (request.enabled == RESTORE && pending != null && pending.manual
                    && (!pending.recovery || !pending.settingConfirmed)) {
                // 手动下发及其未确认写库的恢复任务均保留开启意图、重试与挂起恢复，只合并等待中的补读。
                pending.boot = request;
            } else {
                listenerRecoveries = 0;
                recoverContext = null;
                recoverUser = -1;
                recoverUnconfirmedManual = false;
                recoveryEpoch++;
                if (pending != null && pending.future != null) pending.future.cancel(false);
                pending = request;
            }
        }
        try {
            request.user = ActivityManager.getCurrentUser();
        } catch (RuntimeException unavailable) {
            request.user = -1;
        }
        synchronized (MarbleTouch.class) {
            if (pending == null || (pending != request && pending.boot != request)) return;
            request.ready = true;
            if (!pending.resolveBoot() && pending == request) request.schedule(0);
            takePendingRecoveryLocked();
        }
    }

    // 持类锁调用。补读查用户和手动任务结束，谁后完成就由谁决定是否接续。
    private boolean resolveBoot() {
        if (!ready || boot == null || !boot.ready) return false;
        if (user >= 0 && boot.user >= 0 && user != boot.user) {
            // 换用户立即取消旧任务，并重置旧用户的恢复预算与挂起状态，确保新用户拥有完整预算。
            if (future != null) future.cancel(false);
            listenerRecoveries = 0;
            recoverContext = null;
            recoverUser = -1;
            recoverUnconfirmedManual = false;
            recoveryEpoch++;
        } else {
            if (!finished) return false;
            if (retries > MAX_RETRIES || (sentUser >= 0 && sentUser == boot.user && (retries == 0 || recovery))) {
                pending = null;
                return true;
            }
            boot.retries = retries;
            if (retries == 0) boot.sentUser = sentUser;
        }
        pending = boot;
        boot.schedule(0);
        return true;
    }

    private void schedule(long delay) {
        try {
            future = worker.schedule(this, delay, TimeUnit.MILLISECONDS);
        } catch (RuntimeException rejected) {
            pending = null;
            Slog.w(TAG, "双击亮屏任务调度失败");
        }
    }

    // 持类锁调用。首次手动请求或未确认写库的手动恢复仍有效；普通重试期间有补读时交由补读核对最新值。
    private boolean currentLocked() {
        return pending == this && (!recovery || epoch == recoveryEpoch)
                && (retries == 0 || boot == null || (recovery && manual && !settingConfirmed));
    }

    private boolean current() {
        synchronized (MarbleTouch.class) {
            return currentLocked();
        }
    }

    private boolean deliver() {
        if (!current()) return true;
        int value = enabled;
        try {
            int now = ActivityManager.getCurrentUser();
            if (now < 0) return false;
            if (user >= 0 && user != now) return true;
            // 只有同一用户已成功下发的首次手动操作，才可取代本次补读。
            if (sentUser == now) return true;
            // 有权限的首次调用允许先于设置写入。重试、监听恢复、首次用户未知时必须由最新设置确认。
            if (enabled == RESTORE || recovery || retries != 0 || user < 0) {
                if (context == null) return true;
                if (user < 0) user = now;
                int setting = Settings.Secure.getIntForUser(context.getContentResolver(),
                        "wakeup_double_switch_state", -1, now);
                // Secure 暂时不可用也会返回缺省值。保留剩余机会，绝不向硬件传缺省值。
                if (setting == -1) return false;
                if (setting != 0 && setting != 1) return true;
                // 同用户刚完成手动开启但原调用方尚未落盘时，开机补读读到旧值 0 只等待重试，不反向关闭硬件。
                if (enabled == RESTORE && setting == 0 && hasUnconfirmedManual(now)) return false;
                // 手动下发可以早于写库。首次匹配前只用剩余重试等写库，不向 HAL 发送旧值。
                // 已确认后再变化则取消。观察器、初始化和自动关闭仍立即服从新设置。
                if (enabled != RESTORE && enabled != setting) return !manual || settingConfirmed;
                settingConfirmed = true;
                value = setting;
                int confirmed = ActivityManager.getCurrentUser();
                if (confirmed < 0) return false;
                if (now != confirmed) return true;
            }
        } catch (RuntimeException unavailable) {
            Slog.w(TAG, "双击亮屏设置读取失败");
            return false;
        }
        return !current() || send(value);
    }

    @Override public void run() {
        boolean done = deliver();
        synchronized (MarbleTouch.class) {
            if (pending != this) return;
            if (!done && context != null && ++retries <= MAX_RETRIES) {
                schedule(500L << (retries - 1));
            } else if (boot == null) {
                pending = null;
            } else {
                finished = true;
                resolveBoot();
            }
            takePendingRecoveryLocked();
        }
    }

    private boolean send(int value) {
        File gesture = new File("/sys/class/touch/touch_dev/gesture_double_tap_enabled");
        File state = new File(gesture.getParentFile(), "gesture_double_tap_state");
        boolean oneshot = state.exists();
        boolean hasNode = gesture.exists();
        boolean fastSkip = false;
        synchronized (MarbleTouch.class) {
            MarbleTap cur = listener;
            if (oneshot && syncedNodeValue == value
                    && (value == 0 || (cur != null && cur.isAlive()))) {
                fastSkip = true;
            }
        }
        IHwBinder service = null;
        if (!fastSkip) {
            try {
                service = HwBinder.getService(HAL, "default", false);
            } catch (Exception unavailable) {
                service = null;
            }
        }
        // 查找服务之后再核对用户，避免慢查询期间替旧用户下发。
        try {
            int confirmed = ActivityManager.getCurrentUser();
            if (confirmed < 0) return false;
            if (user != confirmed || !current()) return true;
        } catch (RuntimeException unavailable) {
            Slog.w(TAG, "双击亮屏：当前用户查询失败");
            return false;
        }

        // 荣耀开关仍由原调用方保存。电源服务观察的是另一个键，按同一用户同步。
        boolean synced;
        try {
            synced = Settings.Secure.putIntForUser(context.getContentResolver(),
                    "double_tap_to_wake", value, user);
        } catch (RuntimeException unavailable) {
            synced = false;
        }
        if (!current()) return true;

        String node = hasNode ? "失败" : "缺省";
        MarbleTap active = null;
        MarbleTap created = null;
        boolean skipHardware = false;
        boolean allowCreate = true;
        synchronized (MarbleTouch.class) {
            active = listener;
            boolean needListener = oneshot && value == 1 && (active == null || !active.isAlive());
            if (oneshot && value == 1 && !needListener) {
                // 只要选定复用存活监听，即标记本任务已接管监听，避免写节点期间监听退出绕过预算。
                listenerCreated = true;
            }
            if (oneshot && syncedNodeValue == value && !needListener) {
                // 硬件节点已确认且监听正常存活，电源设置重试阶段不再重复写节点或打断监听。
                skipHardware = true;
            } else if (needListener && listenerCreated) {
                // 同一任务重试期间若需要重建已死亡的监听，与异常退出恢复共享同一上限预算。
                if (listenerRecoveries >= MAX_RETRIES) {
                    Slog.w(TAG, "双击亮屏事件监听恢复次数已达上限");
                    recoverContext = null;
                    recoverUser = -1;
                    recoverUnconfirmedManual = false;
                    allowCreate = false;
                    if (syncedNodeValue == value) skipHardware = true;
                } else {
                    listenerRecoveries++;
                    recoverContext = null;
                    recoverUser = -1;
                    recoverUnconfirmedManual = false;
                }
            }
            if (!skipHardware && oneshot && listener != null) listener.user = -1;
        }
        if (skipHardware) {
            node = "确认";
        } else if (hasNode) {
            try {
                if (oneshot && value == 1 && allowCreate && (active == null || !active.isAlive())) {
                    created = new MarbleTap(context, state);
                }
                try (FileOutputStream out = new FileOutputStream(gesture)) {
                    out.write('0' + value);
                }
                node = Files.readString(gesture.toPath()).trim().equals(Integer.toString(value))
                        ? "确认" : "回读不符";
            } catch (IOException | SecurityException failure) {
                Slog.w(TAG, "双击亮屏节点访问失败");
            }
        }
        if (!current()) {
            if (created != null) created.close();
            return true;
        }
        if (oneshot && node.equals("确认")) syncedNodeValue = value;
        if (created != null) {
            if (node.equals("确认")) {
                created.user = user;
                created.unconfirmedManual = manual && !settingConfirmed;
                boolean start;
                synchronized (MarbleTouch.class) {
                    start = currentLocked();
                    if (start) {
                        listener = created;
                        recoverContext = null;
                        recoverUser = -1;
                        recoverUnconfirmedManual = false;
                    }
                }
                if (start) {
                    listenerCreated = true;
                    created.start();
                } else {
                    created.close();
                }
            } else {
                created.close();
            }
        } else if (!skipHardware && oneshot && value == 1 && node.equals("确认") && allowCreate) {
            synchronized (MarbleTouch.class) {
                if (listener == active && active != null && active.isAlive()) {
                    active.user = user;
                    active.unconfirmedManual = manual && !settingConfirmed;
                    listenerCreated = true;
                } else {
                    recoverContext = context;
                    recoverUser = user;
                    recoverUnconfirmedManual = manual && !settingConfirmed;
                }
            }
        }

        // Lunaris 的 ioctl 只取两个整数。写 (0,14,value) 会把单击置为开启。
        // 旧服务又只返回第一个整数，保留原始回读作诊断，不能拿它确认双击。
        boolean delivered = oneshot && node.equals("确认");
        String hal = skipHardware ? "复用" : "离线";
        String readback = "未读";
        if (!skipHardware && service != null) {
            try {
                if (oneshot) {
                    hal = "仅读";
                    readback = Integer.toString(transact(service, 2, value));
                } else {
                    // 无一次性事件节点的旧底包仍走原有小米接口。
                    hal = transact(service, 1, value) == 0 ? "确认" : "拒绝";
                    if (hasNode && hal.equals("确认")) {
                        int actual = transact(service, 2, value);
                        readback = Integer.toString(actual);
                        if (actual != value) hal = "回读不符";
                    }
                    delivered = (!hasNode || node.equals("确认")) && hal.equals("确认");
                }
            } catch (Exception failure) {
                hal = "失败";
            }
        }
        boolean done = delivered && synced;
        if (done) sentUser = user;
        String summary = "双击亮屏=" + value + " 节点=" + node + " HAL=" + hal
                + " getModeCurValue(0,14)=" + readback + " 电源设置=" + (synced ? "确认" : "失败");
        if (done) Slog.i(TAG, summary);
        else Slog.w(TAG, summary);
        return done;
    }

    private static int transact(IHwBinder service, int code, int value) throws Exception {
        HwParcel request = new HwParcel();
        HwParcel reply = new HwParcel();
        try {
            request.writeInterfaceToken(HAL);
            request.writeInt32(0);
            request.writeInt32(14);
            if (code == 1) request.writeInt32(value);
            service.transact(code, request, reply, 0);
            reply.verifySuccess();
            return reply.readInt32();
        } finally {
            request.releaseTemporaryStorage();
            request.release();
            reply.release();
        }
    }
}

// 驱动对双击发 sysfs_notify，读状态会清除事件。只由这一个线程消费，
// 平时阻塞等待，不占用串行下发线程，也不定时唤醒设备。
final class MarbleTap extends Thread {
    private final Context context;
    private final FileInputStream input;
    volatile int user = -1;
    volatile boolean unconfirmedManual;

    MarbleTap(Context context, File state) throws IOException {
        super("MarbleDoubleTap");
        this.context = context;
        input = new FileInputStream(state);
        // 开启硬件之前先清掉旧通知。首次读取失败交回原来的有限重试。
        try {
            input.read();
        } catch (IOException failure) {
            input.close();
            throw failure;
        }
    }

    void close() {
        try {
            input.close();
        } catch (IOException ignored) {
        }
    }

    @Override public void run() {
        try (FileInputStream stream = input) {
            StructPollfd fd = new StructPollfd();
            fd.fd = stream.getFD();
            fd.events = (short) OsConstants.POLLPRI;
            StructPollfd[] events = {fd};
            Slog.i(MarbleTouch.TAG, "双击亮屏事件监听就绪");
            while (true) {
                try {
                    Os.poll(events, -1);
                } catch (ErrnoException error) {
                    if (error.errno == OsConstants.EINTR) continue;
                    throw error;
                }
                // 内核可能同时返回 POLLERR 和 POLLPRI。
                if ((fd.revents & OsConstants.POLLPRI) == 0) break;
                stream.getChannel().position(0);
                if (stream.read() == '1' && user >= 0) {
                    MarbleTouch.markListenerHealthy();
                    dispatch();
                }
            }
        } catch (IOException | ErrnoException | SecurityException failure) {
            Slog.w(MarbleTouch.TAG, "双击亮屏事件读取失败");
        }
        Slog.w(MarbleTouch.TAG, "双击亮屏事件监听退出");
        MarbleTouch.onListenerExit(this, context);
    }

    private void dispatch() {
        try {
            int owner = user;
            PowerManager power = context.getSystemService(PowerManager.class);
            if (power.isInteractive() || owner != ActivityManager.getCurrentUser()) return;
            if (Settings.Secure.getIntForUser(context.getContentResolver(),
                    "wakeup_double_switch_state", -1, owner) != 1
                    || user != owner || ActivityManager.getCurrentUser() != owner) return;
            if (!MarbleTouch.confirmListenerSetting(this, owner)) return;
            // 只在处理事件期间保持处理器运行，覆盖荣耀的距离传感器采样。
            PowerManager.WakeLock lock = power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "EasyWakeUpManager:DoubleTap");
            lock.acquire(1000);
            try {
                // 管理器在发起下发之前已经初始化。131 是本机配置的双击键，
                // 直接交给荣耀策略做遮挡检测、亮屏和自动关闭计时，不向应用注入按键。
                boolean handled = EasyWakeUpManager.getInstance(context, null)
                        .handleWakeUpKey(new KeyEvent(KeyEvent.ACTION_DOWN, 131), -1);
                Slog.i(MarbleTouch.TAG, "双击事件=1 策略=" + (handled ? "接收" : "未接收"));
            } finally {
                lock.release();
            }
        } catch (RuntimeException unavailable) {
            Slog.w(MarbleTouch.TAG, "双击亮屏事件处理失败");
        }
    }
}
