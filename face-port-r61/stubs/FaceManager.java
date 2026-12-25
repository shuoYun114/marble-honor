package android.hardware.face;

import android.os.CancellationSignal;
import android.os.Handler;
import java.util.ArrayList;
import java.util.List;

// 仅供 JVM 回归，D8 的输入严格限定在 MarbleFace*.class。
public class FaceManager {
    public static boolean emptyOnNextQuery, interrupted, syncError, throwAuth;
    public static int instances;
    private final IFaceService remote;
    public static int lockout, revokes, calls;
    public static boolean available = true, delay;
    public static final List<Face> faces = new ArrayList<>();
    public static CancellationSignal cancel;
    public static GenerateChallengeCallback challenge;
    public static EnrollmentCallback enrollment;
    public static RemovalCallback removal;
    public static AuthenticationCallback auth;
    public static byte[] expected;
    public static android.view.Surface preview;
    public FaceManager(android.content.Context c, IFaceService service) { c.getMainThreadHandler(); remote = service; instances++; }
    public List<FaceSensorPropertiesInternal> getSensorPropertiesInternal() {
        return available ? List.of(new FaceSensorPropertiesInternal()) : List.of();
    }
    public boolean isHardwareDetected() { return available; }
    public int getLockoutModeForUser(int id, int u) {
        try { return remote.getLockoutModeForUser(id, u); }
        catch (android.os.RemoteException ignored) { return 0; } // 荣耀框架吞掉通信异常
    }
    public List<Face> getEnrolledFaces(int u) {
        assert u == 0;
        // 对照荣耀框架，内部二次查询传感器列表为空时报告空模板列表。
        if (emptyOnNextQuery) { emptyOnNextQuery = false; return List.of(); }
        return faces;
    }
    public interface GenerateChallengeCallback { void onGenerateChallengeResult(int s, int u, long c); }
    public void generateChallenge(int id, int u, GenerateChallengeCallback cb) {
        assert id == 8 && u == 0;
        challenge = cb;
        if (!delay) new Thread(() -> cb.onGenerateChallengeResult(id, u, 42L)).start();
    }
    public void revokeChallenge(int id, int u, long n) { assert u == 0 && id == 8 && n == 42L; revokes++; }
    public abstract static class EnrollmentCallback {
        public abstract void onEnrollmentProgress(int remaining);
        public abstract void onEnrollmentError(int error, CharSequence detail);
    }
    public void enroll(int u, byte[] hat, CancellationSignal signal, EnrollmentCallback cb, int[] disabled,
                       android.view.Surface surface, boolean debug, FaceEnrollOptions options) {
        assert u == 0 && expected == hat && disabled.length == 0 && !debug && options != null;
        calls++; enrollment = cb; preview = surface; cancel = signal;
    }
    public abstract static class RemovalCallback {
        public abstract void onRemovalError(Face f, int error, CharSequence detail);
        public abstract void onRemovalSucceeded(Face face, int remaining);
    }
    public void remove(Face f, int u, RemovalCallback cb) { assert u == 0; faces.remove(f); removal = cb; calls++; }
    public void removeAll(int u, RemovalCallback cb) { assert u == 0;
        cb.onRemovalError(null, 0, "");
        faces.clear(); removal = cb; calls++; }
    public static class AuthenticationResult {
        private final Face face;
        private final int user;
        public AuthenticationResult(Face f, int u) { face = f; user = u; }
        public Face getFace() { return face; }
        public int getUserId() { return user; }
    }
    public abstract static class AuthenticationCallback {
        public abstract void onAuthenticationFailed();
        public abstract void onAuthenticationError(int code, CharSequence detail);
        public abstract void onAuthenticationSucceeded(AuthenticationResult result);
    }
    public void authenticate(android.hardware.biometrics.CryptoObject crypto, CancellationSignal signal,
                             AuthenticationCallback cb, Handler handler, int u) {
        assert u == 0 && handler != null && crypto == null;
        auth = cb; cancel = signal; calls++;
        if (syncError) cb.onAuthenticationError(1, "");
        if (throwAuth) throw new IllegalStateException();
    }
}
