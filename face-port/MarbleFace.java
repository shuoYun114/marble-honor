package hihonor.android.security.facerecognition;

import android.app.ActivityManager;
import android.app.ActivityThread;
import android.app.KeyguardManager;
import android.app.admin.DevicePolicyManager;
import android.content.Context;
import android.content.ContextWrapper;
import android.hardware.face.Face;
import android.hardware.face.FaceEnrollOptions;
import android.hardware.face.FaceManager;
import android.hardware.face.FaceSensorPropertiesInternal;
import android.hardware.face.IFaceService;
import android.os.CancellationSignal;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.os.ServiceManager;
import android.os.UserHandle;
import android.os.UserManager;
import android.view.Surface;
import com.android.internal.widget.LockPatternUtils;
import hihonor.android.security.facerecognition.FaceRecognizeManagerImpl.FaceInfo;
import hihonor.android.security.facerecognition.FaceRecognizeManagerImpl.FaceRecognizeCallback;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

// 只连接系统 FaceService。模板、授权令牌验证、锁定和识别均交由原有服务处理。
final class MarbleFace {
    private static final int OWNER = 0;
    private static final int ENROLL = 1, AUTH = 2, REMOVE = 3;
    private static final int RESULT = 1, CANCEL = 2, FACE_ID = 6;
    private static final int FAILED = 1, MISMATCH = 3, TIMEOUT = 4, LOCKED = 8;
    private static final String SETTINGS = "com.android.settings", UI = "com.android.systemui";
    private final Context app;
    private final boolean settings;
    private FaceRecognizeCallback callback;
    private Request current;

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
    private static Callbacks callbacks;
    private static FaceManager manager;
    private static synchronized FaceManager service(Context app) {
        if (manager == null) {
            IFaceService binder = IFaceService.Stub.asInterface(ServiceManager.checkService("face"));
            if (binder == null) throw new IllegalStateException();
            if (callbacks == null) callbacks = new Callbacks(app);
            manager = new FaceManager(callbacks, binder);
        }
        return manager;
    }
    private FaceManager face() { return service(app); }
    private int sensor() {
        if (!owner()) throw new IllegalStateException();
        List<FaceSensorPropertiesInternal> list = face().getSensorPropertiesInternal();
        if (list.size() != 1 || list.get(0).sensorId < 0) throw new IllegalStateException();
        return list.get(0).sensorId;
    }
    int init() {
        try { return sensor() >= 0 && face().isHardwareDetected() ? 0 : -1; }
        catch (RuntimeException unavailable) { return -1; }
    }
    int getLockoutMode() {
        try { return face().getLockoutModeForUser(sensor(), OWNER); }
        catch (RuntimeException unavailable) { return 2; }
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
    private synchronized void closeChallenge(Challenge challenge) {
        if (challenge == null) return;
        if (pending == challenge) pending = null;
        challenge.close();
    }
    long preEnroll() {
        if (!allowed(false)) return 0;
        Challenge challenge = null;
        try {
            int id = sensor();
            if (Looper.myLooper() == callbacks.handler.getLooper()) return 0;
            synchronized (this) {
                if (current != null || pending != null) return 0;
                challenge = pending = new Challenge(face(), id);
            }
            face().generateChallenge(id, OWNER, challenge);
            if (challenge.ready.await(1200, TimeUnit.MILLISECONDS) && allowed(false)) {
                final Challenge received = challenge;
                if (callbacks.handler.postDelayed(() -> closeChallenge(received), 120000)) return received.result();
            }
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
        } catch (RuntimeException unavailable) { /* 下面撤销 */ }
        closeChallenge(challenge);
        return 0;
    }
    synchronized void postEnroll() { closeChallenge(pending); }

    private static final class Request {
        final int id, type;
        final CancellationSignal signal = new CancellationSignal();
        Request(int id, int type) { this.id = id; this.type = type; }
    }
    private synchronized Request begin(int id, int type) {
        if (current != null || callback == null) return null;
        return current = new Request(id, type);
    }
    private void stop(Request request) {
        try { request.signal.cancel(); } catch (RuntimeException unavailable) { /* 已脱离该请求 */ }
    }
    private synchronized int abort(int id, int type) {
        Request request = current;
        if (request == null || request.id != id || request.type != type) return -1;
        current = null;
        stop(request);
        if (type == ENROLL) postEnroll();
        return 0;
    }
    synchronized void setCallback(FaceRecognizeCallback cb) {
        if (callback != cb) release();
        callback = cb;
    }
    synchronized int release() {
        if (current != null) abort(current.id, current.type);
        postEnroll();
        return 0;
    }
    int cancelAuthenticate(long id) { return id == (int) id ? abort((int)id, AUTH) : -1; }
    int cancelEnroll(int id) { return abort(id, ENROLL); }

    private synchronized void finish(Request request, int error) {
        if (current != request) return;
        current = null;
        if (request.type == ENROLL) postEnroll();
        if (callback != null && owner()) callback.onCallbackEvent(request.id, request.type, RESULT, error);
    }
    private synchronized void error(Request request, int code) {
        if (current != request) return;
        if (code == 5) {
            current = null;
            if (request.type == ENROLL) postEnroll();
            if (callback != null && owner()) callback.onCallbackEvent(request.id, request.type, CANCEL, 2);
        } else if (code == 3) finish(request, TIMEOUT);
        else if (request.type == AUTH && (code == 7 || code == 9)) finish(request, LOCKED);
        else finish(request, FAILED);
    }

    private List<Face> templates() {
        sensor();
        return face().getEnrolledFaces(OWNER);
    }
    private Face find(int id) {
        if (id <= 0) return null;
        for (Face f : templates()) if (f.getBiometricId() == id) return f;
        return null;
    }
    int[] getEnrolledFaceIDs() { return getEnrolledFaceIDs(0); }
    int[] getEnrolledFaceIDs(int type) {
        if (type == 0) try {
            int[] ids = getIdsForEnrollment();
            if (owner()) return ids;
        } catch (RuntimeException unavailable) { /* 无法确认 */ }
        return new int[0];
    }
    FaceInfo getFaceInfo(int id) { return getFaceInfo(0, id); }
    FaceInfo getFaceInfo(int type, int id) {
        if (type == 0) try {
            Face f = find(id);
            if (f != null && owner()) {
                FaceInfo info = new FaceInfo();
                info.faceId = id;
                info.name = f.getName() == null ? "" : f.getName().toString();
                return info;
            }
        } catch (RuntimeException unavailable) { /* 无法确认 */ }
        return null;
    }

    synchronized int enroll(int id, int flags, byte[] hardwareAuthToken, Surface preview) {
        if ((flags != -1 && flags != 0) || !allowed(false) || hardwareAuthToken == null || hardwareAuthToken.length != 69
                || pending == null || callback == null || current != null) return -1;
        try {
            int[] existing = getIdsForEnrollment();
            if (!pending.consume(sensor())) return -1;
            Request request = begin(id, ENROLL);
            face().enroll(OWNER, hardwareAuthToken, request.signal, new FaceManager.EnrollmentCallback() {
                @Override public void onEnrollmentError(int code, CharSequence message) { error(request, code); }
                @Override public void onEnrollmentProgress(int remaining) {
                    if (remaining == 0) enrolled(request, existing);
                }
            }, new int[0], preview, false, new FaceEnrollOptions.Builder().build());
            return 0;
        } catch (RuntimeException unavailable) { release(); return -1; }
    }
    private int[] getIdsForEnrollment() {
        List<Face> list = templates();
        int[] ids = new int[list.size()];
        for (int i=0; i<ids.length; i++) ids[i] = list.get(i).getBiometricId();
        return ids;
    }
    private synchronized void enrolled(Request request, int[] existing) {
        if (current != request) return;
        int added = 0;
        try {
            outer: for (int id : getIdsForEnrollment()) {
                for (int previous : existing) if (id == previous) continue outer;
                if (added != 0 || id <= 0) { added = 0; break; }
                added = id;
            }
        } catch (RuntimeException unavailable) { added = 0; }
        if (added <= 0 || !allowed(false)) { finish(request, FAILED); return; }
        callback.onCallbackEvent(request.id, ENROLL, FACE_ID, added);
        finish(request, 0);
    }

    int remove(int requestId, int id) { return remove(requestId, 0, id); }
    synchronized int remove(int requestId, int type, int id) {
        if (type != 0 || id < 0 || !settings || !owner() || current != null || callback == null) return -1;
        try {
            if (app.getSystemService(KeyguardManager.class).isDeviceLocked()) return -1;
            Face selected = id == 0 ? null : find(id);
            if (id != 0 && selected == null) return -1;
            sensor();
            Request request = begin(requestId, REMOVE);
            FaceManager.RemovalCallback removed = new FaceManager.RemovalCallback() {
                @Override public void onRemovalError(Face f, int code, CharSequence message) { finish(request, FAILED); }
                @Override public void onRemovalSucceeded(Face f, int remaining) {
                    if (remaining != 0) return;
                    try { finish(request, (id == 0 ? templates().isEmpty() : find(id) == null) ? 0 : FAILED); }
                    catch (RuntimeException unavailable) { finish(request, FAILED); }
                }
            };
            if (id == 0) face().removeAll(OWNER, removed);
            else face().remove(selected, OWNER, removed);
            return 0;
        } catch (RuntimeException unavailable) { release(); return -1; }
    }

    synchronized int authenticate(long id, int flags, Surface preview) {
        if (id != (int) id || flags != 0 || preview != null || !allowed(true) || getLockoutMode() != 0) return -1;
        Request request = begin((int) id, AUTH);
        if (request == null) return -1;
        try {
            face().authenticate(null, request.signal, new FaceManager.AuthenticationCallback() {
                @Override public void onAuthenticationError(int code, CharSequence message) { error(request, code); }
                @Override public void onAuthenticationFailed() { finish(request, MISMATCH); stop(request); }
                @Override public void onAuthenticationSucceeded(FaceManager.AuthenticationResult result) {
                    authenticated(request, result);
                }
            }, callbacks.handler, OWNER);
            return 0;
        } catch (RuntimeException unavailable) { abort(request.id, AUTH); return -1; }
    }
    private synchronized void authenticated(Request request, FaceManager.AuthenticationResult result) {
        if (current != request) return;
        boolean verified = false;
        try {
            verified = result != null && result.getUserId() == OWNER && result.getFace() != null
                    && find(result.getFace().getBiometricId()) != null && getLockoutMode() == 0
                    && allowed(true) && !request.signal.isCanceled();
        } catch (RuntimeException unavailable) { /* 不得放行 */ }
        finish(request, verified ? 0 : FAILED);
    }
}
