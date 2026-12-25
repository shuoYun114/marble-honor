package hihonor.android.security.facerecognition;

import android.app.ActivityManager;
import android.app.ActivityThread;
import android.app.KeyguardManager;
import android.app.admin.DevicePolicyManager;
import android.content.Context;
import android.content.ContextWrapper;
import android.content.SharedPreferences;
import android.hardware.face.Face;
import android.hardware.face.FaceEnrollOptions;
import android.hardware.face.FaceManager;
import android.hardware.face.FaceSensorPropertiesInternal;
import android.hardware.face.IFaceService;
import android.os.CancellationSignal;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.os.IBinder;
import android.os.RemoteException;
import android.os.SystemClock;
import android.os.SystemProperties;
import android.os.ServiceManager;
import android.os.UserHandle;
import android.os.UserManager;
import android.view.Surface;
import com.android.internal.widget.LockPatternUtils;
import hihonor.android.security.facerecognition.FaceRecognizeManagerImpl.FaceInfo;
import hihonor.android.security.facerecognition.FaceRecognizeManagerImpl.FaceRecognitionAbility;
import hihonor.android.security.facerecognition.FaceRecognizeManagerImpl.FaceRecognizeCallback;
import java.util.List;
import java.util.Set;
import java.util.HashSet;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

// 只连接系统 FaceService。模板、授权令牌验证、锁定和识别均交由原有服务处理。
// r61 补充荣耀设置与锁屏所需查询、失败计数、重置、命名持久化与 ALL_FACE_TYPE(100) 支持，
// 避免穿透到易崩溃的荣耀原厂 HnFaceRecognizeService。
final class MarbleFace {
    private static final int OWNER = 0;
    private static final int ENROLL = 1, AUTH = 2, REMOVE = 3;
    private static final int RESULT = 1, CANCEL = 2, FACE_ID = 6;
    private static final int FAILED = 1, MISMATCH = 3, TIMEOUT = 4, LOCKED = 8;
    private static final int TYPE_NORMAL = 0, TYPE_ALL = 100;
    private static final int MAX_AUTH_FAILURES = failureLimit();
    private static final long TEMP_LOCKOUT_MS = 30000L;
    private static final int MAX_NAME_LEN = 64;
    private static final String NAME_PREFS = "marble_face_names";
    private static final String NAME_KEY_PREFIX = "face_name_";
    private static final String SETTINGS = "com.android.settings", UI = "com.android.systemui";
    private final Context app;
    private final boolean settings;
    private FaceRecognizeCallback callback;
    private Request current;
    private int failedCount;

    private MarbleFace(Context context, FaceRecognizeCallback cb, boolean settings) {
        app = context;
        callback = cb;
        this.settings = settings;
    }

    static MarbleFace create(Context context, FaceRecognizeCallback cb) {
        try {
            String pkg = ActivityThread.currentPackageName();
            if ((!SETTINGS.equals(pkg) && !UI.equals(pkg)) || context == null
                    || !pkg.equals(context.getOpPackageName()) || UserHandle.myUserId() != OWNER) return null;
            Context app = context.getApplicationContext();
            if (app == null || !pkg.equals(app.getOpPackageName())) return null;
            return new MarbleFace(app, cb, SETTINGS.equals(pkg));
        } catch (RuntimeException unavailable) { return null; }
    }

    private boolean owner() {
        try {
            return ActivityManager.getCurrentUser() == OWNER && UserHandle.myUserId() == OWNER
                    && app.getSystemService(UserManager.class).isUserUnlocked();
        } catch (RuntimeException unavailable) { return false; }
    }

    private boolean supportedType(int type) {
        return type == TYPE_NORMAL || type == TYPE_ALL;
    }

    private boolean allowed(boolean forUnlock) {
        if (!owner() || settings == forUnlock) return false;
        try {
            KeyguardManager keyguard = app.getSystemService(KeyguardManager.class);
            int policy = app.getSystemService(DevicePolicyManager.class).getKeyguardDisabledFeatures(null);
            if (!keyguard.isDeviceSecure() || (policy & DevicePolicyManager.KEYGUARD_DISABLE_FACE) != 0) return false;
            if (!forUnlock) return !keyguard.isDeviceLocked();
            LockPatternUtils lock = new LockPatternUtils(app);
            return keyguard.isKeyguardLocked() && keyguard.isDeviceLocked()
                    && lock.getStrongAuthForUser(OWNER) == 0 && lock.isBiometricAllowedForUser(OWNER);
        } catch (RuntimeException unavailable) { return false; }
    }

    // FaceManager 默认往 Context 主线程投递。同步 preEnroll 的回调不能依赖等待它的线程。
    private static final class Callbacks extends ContextWrapper {
        final Handler handler;
        Callbacks(Context app) {
            super(app);
            HandlerThread thread = new HandlerThread("MarbleFaceCallbacks");
            thread.start();
            handler = new Handler(thread.getLooper());
        }
        @Override public Handler getMainThreadHandler() { return handler; }
    }
    private static volatile Callbacks callbacks;
    private static Connection cached;
    private static final class Connection {
        final IBinder binder;
        final IFaceService remote;
        final FaceManager manager;
        Connection(IBinder binder) {
            this.binder = binder;
            remote = IFaceService.Stub.asInterface(binder);
            if (remote == null) throw new IllegalStateException();
            manager = new FaceManager(callbacks, remote);
        }
        boolean alive() {
            return binder.isBinderAlive() && binder == ServiceManager.checkService("face");
        }
    }
    private static synchronized Handler handler(Context app) {
        if (callbacks == null) callbacks = new Callbacks(app);
        return callbacks.handler;
    }
    private static synchronized Connection service(Context app) {
        if (cached == null || !cached.alive()) {
            cached = null;
            IBinder binder = ServiceManager.checkService("face");
            if (binder == null || !binder.isBinderAlive()) throw new IllegalStateException();
            handler(app);
            cached = new Connection(binder);
        }
        return cached;
    }
    private Connection connection() {
        if (!owner()) throw new IllegalStateException();
        return service(app);
    }
    private int sensor(Connection connection) {
        List<FaceSensorPropertiesInternal> list = connection.manager.getSensorPropertiesInternal();
        if (list == null || list.size() != 1 || list.get(0).sensorId < 0 || !connection.alive()) {
            throw new IllegalStateException();
        }
        return list.get(0).sensorId;
    }
    int init() {
        try {
            Connection c = connection();
            return sensor(c) >= 0 && c.manager.isHardwareDetected() ? 0 : -1;
        } catch (RuntimeException unavailable) { return -1; }
    }
    int getHardwareSupportType() {
        // 2D 模式 faceMode=1、支持位 support=1 -> (1 << 1) | 1 = 3；硬件不可用返回 0。
        return init() == 0 ? 3 : 0;
    }
    FaceRecognitionAbility getFaceRecognitionAbility() {
        if (init() != 0) return null;
        FaceRecognitionAbility ability = new FaceRecognitionAbility();
        ability.isFaceRecognitionSupport = true;
        ability.faceMode = 1;
        ability.secureLevel = 0;
        ability.reserve = 0;
        return ability;
    }
    int getAngleDim() {
        // 2D 人脸仅单角度维度，硬件不可用返回 -1。
        return init() == 0 ? 1 : -1;
    }
    private static int failureLimit() {
        try { return SystemProperties.getBoolean("ro.config.weakauth_face_limit", false) ? 3 : 5; }
        catch (RuntimeException | LinkageError unavailable) { return 5; }
    }
    private static final int UNKNOWN = -1;
    private int lastMode;
    private long deadline;

    // 荣耀 FaceManager 会把通信错误变成 0。直接查询同一连接的服务，未知时禁止认证。
    private int lockout(Connection c, Request request, boolean reset) {
        int mode;
        try {
            mode = c.remote.getLockoutModeForUser(sensor(c), OWNER);
            if (!c.alive() || mode < 0 || mode > 2) return UNKNOWN;
        } catch (RemoteException | RuntimeException unavailable) { return UNKNOWN; }
        long now = SystemClock.elapsedRealtime();
        synchronized (this) {
            if (request != null && current != request) return UNKNOWN;
            if (mode == 0 && (lastMode != 0 || reset)) {
                failedCount = 0;
                deadline = 0;
            } else if (mode == 1 && lastMode != 1) {
                deadline = now + TEMP_LOCKOUT_MS;
            } else if (mode == 2) {
                deadline = 0;
            }
            lastMode = mode;
            // 底层尚未进入锁定时也要遵守锁屏的本地次数上限。
            if (mode == 0 && failedCount >= MAX_AUTH_FAILURES) {
                if (now < deadline) return 1;
                failedCount = 0;
                deadline = 0;
            }
            return mode;
        }
    }
    int getLockoutMode() {
        try { return lockout(connection(), null, false); }
        catch (RuntimeException unavailable) { return UNKNOWN; }
    }
    int getTotalAuthFailedTimes() {
        int mode = getLockoutMode();
        synchronized (this) { return mode > 0 ? MAX_AUTH_FAILURES : failedCount; }
    }
    void resetTimeout() {
        try { lockout(connection(), null, true); }
        catch (RuntimeException unavailable) { /* 无法确认底层状态时不重置 */ }
    }
    int getRemainingNum() {
        if (getLockoutMode() != 0) return 0;
        synchronized (this) { return Math.max(0, MAX_AUTH_FAILURES - failedCount); }
    }
    long getRemainingTime() {
        if (getLockoutMode() != 1) return 0;
        synchronized (this) { return Math.max(0L, deadline - SystemClock.elapsedRealtime()); }
    }
    int setEnrollInfo(int[] rect) {
        // 仅兼容设置端的四坐标矩形，当前未向底层算法下发 ROI。
        return settings && allowed(false) && rect != null && rect.length == 4
                && rect[0] >= 0 && rect[1] >= 0 && rect[0] < rect[2] && rect[1] < rect[3] ? 0 : -1;
    }

    private static final Object NAMES = new Object();
    private static final Set<Integer> dirty = new HashSet<>();
    private SharedPreferences namePrefs() {
        return app.getSharedPreferences(NAME_PREFS, Context.MODE_PRIVATE);
    }
    // 所有名称操作在 NAMES 下串行。提交失败时屏蔽旧名，下次访问重试清理。
    private boolean flushNames() {
        if (dirty.isEmpty()) return true;
        try {
            SharedPreferences.Editor editor = namePrefs().edit();
            if (dirty.contains(0)) editor.clear();
            else for (int id : dirty) editor.remove(NAME_KEY_PREFIX + id);
            if (!editor.commit()) return false;
            dirty.clear();
            return true;
        } catch (RuntimeException unavailable) { return false; }
    }
    private String loadFaceName(int id, CharSequence fallback) {
        synchronized (NAMES) {
            if (settings && id > 0 && (flushNames() || (!dirty.contains(0) && !dirty.contains(id)))) {
                try {
                    String saved = namePrefs().getString(NAME_KEY_PREFIX + id, null);
                    if (saved != null && !saved.isEmpty()) return saved;
                } catch (RuntimeException unavailable) { /* 回退系统默认名 */ }
            }
        }
        return fallback == null ? "" : fallback.toString();
    }
    int rename(int faceId, String name) { return rename(TYPE_NORMAL, faceId, name); }
    int rename(int type, int faceId, String name) {
        if (!supportedType(type) || faceId <= 0 || name == null || !settings || !owner()) return -1;
        String trimmed = name.trim();
        if (trimmed.isEmpty() || trimmed.length() > MAX_NAME_LEN) return -1;
        synchronized (NAMES) {
            try {
                if (app.getSystemService(KeyguardManager.class).isDeviceLocked() || find(faceId) == null
                        || !flushNames()) return -1;
                return namePrefs().edit().putString(NAME_KEY_PREFIX + faceId, trimmed).commit() ? 0 : -1;
            } catch (RuntimeException unavailable) { return -1; }
        }
    }

    private static final class Challenge implements FaceManager.GenerateChallengeCallback {
        final FaceManager service;
        final int sensor;
        final CountDownLatch ready = new CountDownLatch(1);
        private boolean closed, used;
        private long value;
        Challenge(FaceManager service, int sensor) { this.service = service; this.sensor = sensor; }
        public void onGenerateChallengeResult(int id, int user, long received) {
            if (id != sensor || user != OWNER || received == 0) return;
            synchronized (this) {
                if (!closed && value == 0) { value = received; ready.countDown(); return; }
                if (value == received) return;
            }
            revoke(received);
        }
        private void revoke(long challenge) {
            if (challenge == 0) return;
            try { service.revokeChallenge(sensor, OWNER, challenge); }
            catch (RuntimeException unavailable) { /* 不复用已失效的请求 */ }
        }
        synchronized long result() { return closed ? 0 : value; }
        synchronized boolean consume(int id) {
            if (closed || used || id != sensor || value == 0) return false;
            used = true;
            return true;
        }
        void close() {
            long previous;
            synchronized (this) {
                if (closed) return;
                closed = true;
                previous = value;
                value = 0;
                ready.countDown();
            }
            revoke(previous);
        }
    }

    private Challenge pending;
    private void postEnroll(Challenge challenge) {
        if (challenge == null) return;
        synchronized (this) { if (pending == challenge) pending = null; }
        challenge.close();
    }
    long preEnroll() {
        if (!allowed(false)) return 0;
        Challenge challenge = null;
        try {
            Connection c = connection();
            int id = sensor(c);
            if (Looper.myLooper() == callbacks.handler.getLooper()) return 0;
            synchronized (this) {
                if (current != null || pending != null) return 0;
                challenge = pending = new Challenge(c.manager, id);
            }
            c.manager.generateChallenge(id, OWNER, challenge);
            if (challenge.ready.await(1200, TimeUnit.MILLISECONDS) && allowed(false) && c.alive()) {
                final Challenge received = challenge;
                if (callbacks.handler.postDelayed(() -> postEnroll(received), 120000)) return received.result();
            }
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
        } catch (RuntimeException unavailable) { /* 下面撤销 */ }
        postEnroll(challenge);
        return 0;
    }
    void postEnroll() {
        Challenge challenge;
        synchronized (this) { challenge = pending; pending = null; }
        postEnroll(challenge);
    }

    private long generation;
    private final class Request {
        final int id, type;
        final long serial;
        final CancellationSignal signal = new CancellationSignal();
        final Runnable timeout = () -> finish(this, RESULT, TIMEOUT, -1);
        final Challenge challenge;
        Connection connection;
        Request(int id, int type) {
            this.id = id;
            this.type = type;
            serial = ++generation;
            challenge = type == ENROLL ? pending : null;
        }
    }
    private synchronized Request begin(int id, int type) {
        if (current != null || callback == null || (type == ENROLL && pending == null)) return null;
        return current = new Request(id, type);
    }
    private synchronized boolean active(Request request) { return current == request; }
    private void arm(Request request, Connection c) {
        request.connection = c;
        if (!active(request) || !callbacks.handler.postDelayed(request.timeout,
                request.type == ENROLL ? 90000 : 30000)) throw new IllegalStateException();
    }
    private void stop(Request request) {
        try {
            if (callbacks != null) callbacks.handler.removeCallbacks(request.timeout);
        } catch (RuntimeException unavailable) { /* 已由对象归属隔离迟到任务 */ }
        try { request.signal.cancel(); }
        catch (RuntimeException unavailable) { /* 请求已脱离 */ }
        finally { postEnroll(request.challenge); }
    }
    private int abort(int id, int type) {
        Request request;
        synchronized (this) {
            request = current;
            if (request == null || request.id != id || request.type != type) return -1;
            current = null;
        }
        stop(request);
        return 0;
    }
    private void reset(boolean replace, FaceRecognizeCallback cb) {
        Request request;
        Challenge challenge;
        synchronized (this) {
            if (replace && callback == cb) return;
            if (replace) callback = cb;
            generation++;
            request = current;
            current = null;
            challenge = pending;
            pending = null;
        }
        try { if (request != null) stop(request); }
        finally { postEnroll(challenge); }
    }
    void setCallback(FaceRecognizeCallback cb) { reset(true, cb); }
    int release() { reset(false, null); return 0; }
    int cancelAuthenticate(long id) { return id == (int) id ? abort((int)id, AUTH) : -1; }
    int cancelEnroll(int id) { return abort(id, ENROLL); }

    private void send(FaceRecognizeCallback cb, Request request, int event, int value) {
        try { cb.onCallbackEvent(request.id, request.type, event, value); }
        catch (RuntimeException ignored) { /* 消费者异常不得影响清理或下一条已提交的通知 */ }
    }
    private synchronized FaceRecognizeCallback commit(Request request, int event, int result) {
        if (current != request) return null;
        current = null;
        if (request.type == AUTH && event == RESULT) {
            if (result == 0) failedCount = 0;
            if (result == MISMATCH && failedCount < MAX_AUTH_FAILURES && ++failedCount == MAX_AUTH_FAILURES)
                deadline = SystemClock.elapsedRealtime() + TEMP_LOCKOUT_MS;
        }
        return callback;
    }
    private void finish(Request request, int event, int result, int faceId) {
        FaceRecognizeCallback cb = null;
        try {
            if (result == 0 && faceId >= 0) {
                // 与其他实例的改名串行复核，只有抢到终态的请求才能修改名称。
                synchronized (NAMES) {
                    if (!active(request)) return;
                    try {
                        boolean valid = request.type == ENROLL ? find(faceId) != null && allowed(false)
                                : (faceId == 0 ? templates().isEmpty() : find(faceId) == null);
                        if (!valid || !request.connection.alive()) result = FAILED;
                    } catch (RuntimeException unavailable) { result = FAILED; }
                    cb = commit(request, event, result);
                    if (cb != null && result == 0) {
                        dirty.add(faceId);
                        flushNames();
                    }
                }
            } else cb = commit(request, event, result);
        } finally {
            // 撤销与取消先于外部回调，避免重入认证时旧请求仍在占用服务。
            if (cb != null) stop(request);
        }
        if (cb == null || !owner()) return;
        try {
            if (request.type == ENROLL && result == 0) send(cb, request, FACE_ID, faceId);
        } finally { send(cb, request, event, result); }
    }
    private void error(Request request, int code) {
        if (code == 5) finish(request, CANCEL, 2, -1);
        else if (code == 3) finish(request, RESULT, TIMEOUT, -1);
        else if (request.type == AUTH && (code == 7 || code == 9)) {
            synchronized (this) {
                if (current != request) return;
                lastMode = code == 7 ? 1 : 2;
                deadline = code == 7 ? SystemClock.elapsedRealtime() + TEMP_LOCKOUT_MS : 0;
            }
            finish(request, RESULT, LOCKED, -1);
        }
        else finish(request, RESULT, FAILED, -1);
    }
    // 锁屏忽略同步返回值。只为独占该代请求的拒绝投递结果，避免清掉后继认证状态。
    private int rejected(Request request, int reason) {
        FaceRecognizeCallback cb;
        synchronized (this) {
            if (current != request) return -1;
            current = null;
            cb = callback;
        }
        stop(request);
        if (request.type == AUTH) {
            Runnable notice = () -> {
                synchronized (this) {
                    if (generation != request.serial || callback != cb || current != null) return;
                }
                send(cb, request, RESULT, reason);
            };
            try { if (handler(app).post(notice)) return -1; }
            catch (RuntimeException unavailable) { /* 队列不可用时直接通知 */ }
            notice.run();
        }
        return -1;
    }

    private List<Face> templates() {
        Connection c = connection();
        int id = sensor(c);
        // 避免 FaceManager 内部再次查询传感器失败后以空列表表示服务暂不可用。
        try {
            List<Face> list = c.remote.getEnrolledFaces(id, OWNER, app.getOpPackageName());
            if (list == null || sensor(c) != id) throw new IllegalStateException();
            return list;
        } catch (RemoteException unavailable) { throw new IllegalStateException(); }
    }
    private Face find(int id) {
        if (id <= 0) return null;
        for (Face f : templates()) if (f.getBiometricId() == id) return f;
        return null;
    }
    int[] getEnrolledFaceIDs() { return getEnrolledFaceIDs(TYPE_NORMAL); }
    int[] getEnrolledFaceIDs(int type) {
        if (supportedType(type)) try {
            int[] ids = getIdsForEnrollment();
            if (owner()) return ids;
        } catch (RuntimeException unavailable) { /* 无法确认 */ }
        return new int[0];
    }
    FaceInfo getFaceInfo(int id) { return getFaceInfo(TYPE_NORMAL, id); }
    FaceInfo getFaceInfo(int type, int id) {
        if (supportedType(type)) try {
            Face f = find(id);
            if (f != null && owner()) {
                FaceInfo info = new FaceInfo();
                info.faceId = id;
                info.name = loadFaceName(id, f.getName());
                return info;
            }
        } catch (RuntimeException unavailable) { /* 无法确认 */ }
        return null;
    }

    int enroll(int id, int flags, byte[] hardwareAuthToken, Surface preview) {
        if ((flags != -1 && flags != 0) || !allowed(false) || hardwareAuthToken == null
                || hardwareAuthToken.length != 69) return -1;
        Request request = begin(id, ENROLL);
        if (request == null) return -1;
        try {
            Connection c = connection();
            int[] existing = getIdsForEnrollment();
            if (request.challenge.service != c.manager || !request.challenge.consume(sensor(c)))
                return rejected(request, FAILED);
            arm(request, c);
            c.manager.enroll(OWNER, hardwareAuthToken, request.signal, new FaceManager.EnrollmentCallback() {
                @Override public void onEnrollmentError(int code, CharSequence message) { error(request, code); }
                @Override public void onEnrollmentProgress(int remaining) {
                    if (remaining == 0) enrolled(request, existing);
                }
            }, new int[0], preview, false, new FaceEnrollOptions.Builder().build());
            return 0;
        } catch (RuntimeException unavailable) { return rejected(request, FAILED); }
    }
    private int[] getIdsForEnrollment() {
        List<Face> list = templates();
        int[] ids = new int[list.size()];
        for (int i=0; i<ids.length; i++) ids[i] = list.get(i).getBiometricId();
        return ids;
    }
    private void enrolled(Request request, int[] existing) {
        if (!active(request)) return;
        int added = 0;
        try {
            outer: for (int id : getIdsForEnrollment()) {
                for (int previous : existing) if (id == previous) continue outer;
                if (added != 0 || id <= 0) { added = 0; break; }
                added = id;
            }
            if (!request.connection.alive() || !allowed(false)) added = 0;
        } catch (RuntimeException unavailable) { added = 0; }
        finish(request, RESULT, added > 0 ? 0 : FAILED, added);
    }

    int remove(int requestId, int id) { return remove(requestId, TYPE_NORMAL, id); }
    int remove(int requestId, int type, int id) {
        if (!supportedType(type) || id < 0 || !settings || !owner()) return -1;
        Request request = begin(requestId, REMOVE);
        if (request == null) return -1;
        try {
            if (app.getSystemService(KeyguardManager.class).isDeviceLocked()) return rejected(request, FAILED);
            Connection c = connection();
            Face selected = id == 0 ? null : find(id);
            if (id != 0 && selected == null) return rejected(request, FAILED);
            sensor(c);
            FaceManager.RemovalCallback removed = new FaceManager.RemovalCallback() {
                @Override public void onRemovalError(Face f, int code, CharSequence message) {
                    // 荣耀 removeAll 在提交给服务前同步送达零码预通知。
                    if (id == 0 && code == 0) return;
                    finish(request, RESULT, FAILED, -1);
                }
                @Override public void onRemovalSucceeded(Face f, int remaining) {
                    if (remaining != 0 || !active(request)) return;
                    finish(request, RESULT, 0, id);
                }
            };
            arm(request, c);
            if (id == 0) c.manager.removeAll(OWNER, removed);
            else c.manager.remove(selected, OWNER, removed);
            return 0;
        } catch (RuntimeException unavailable) { return rejected(request, FAILED); }
    }

    int authenticate(long id, int flags, Surface preview) {
        if (settings || id != (int) id || flags != 0 || preview != null) return -1;
        Request request = begin((int) id, AUTH);
        if (request == null) return -1;
        try {
            if (!allowed(true)) return rejected(request, FAILED);
            Connection c = connection();
            int mode = lockout(c, request, false);
            if (mode != 0) return rejected(request, mode == UNKNOWN ? FAILED : LOCKED);
            arm(request, c);
            c.manager.authenticate(null, request.signal, new FaceManager.AuthenticationCallback() {
                @Override public void onAuthenticationError(int code, CharSequence message) { error(request, code); }
                @Override public void onAuthenticationFailed() { finish(request, RESULT, MISMATCH, -1); }
                @Override public void onAuthenticationSucceeded(FaceManager.AuthenticationResult result) {
                    authenticated(request, result);
                }
            }, callbacks.handler, OWNER);
            return 0;
        } catch (RuntimeException unavailable) { return rejected(request, FAILED); }
    }
    private void authenticated(Request request, FaceManager.AuthenticationResult result) {
        if (!active(request)) return;
        boolean verified = false;
        try {
            verified = result != null && result.getUserId() == OWNER && result.getFace() != null
                    && find(result.getFace().getBiometricId()) != null && lockout(request.connection, request, false) == 0
                    && allowed(true) && !request.signal.isCanceled();
        } catch (RuntimeException unavailable) { /* 不得放行 */ }
        finish(request, RESULT, verified ? 0 : FAILED, -1);
    }
}
