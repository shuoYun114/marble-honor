package hihonor.android.security.facerecognition;

import android.app.ActivityManager;
import android.app.ActivityThread;
import android.app.KeyguardManager;
import android.app.admin.DevicePolicyManager;
import android.content.Context;
import android.hardware.face.Face;
import android.hardware.face.FaceManager;
import android.hardware.face.FaceManager.AuthenticationResult;
import android.os.Handler;
import android.os.UserManager;
import android.view.Surface;
import com.android.internal.widget.LockPatternUtils;
import java.util.ArrayList;
import java.util.List;

class FaceBehavior {
    static List<String> events = new ArrayList<>();
    static final Face known = new Face(42);
    static final AuthenticationResult matched = new AuthenticationResult(known, 0);
    static MarbleFace create(boolean settings) {
        ActivityThread.pkg = settings ? "com.android.settings" : "com.android.systemui";
        KeyguardManager.locked = !settings;
        MarbleFace bridge = MarbleFace.create(new Context(), (id, type, event, result) ->
                events.add(id + "/" + type + "/" + event + "/" + result));
        assert bridge != null && bridge.init() == 0;
        return bridge;
    }
    public static void main(String[] args) throws Exception {
        FaceManager.faces.add(known);
        switch (args[0]) {
            case "scope": {
                ActivityThread.pkg = "other";
                assert MarbleFace.create(new Context(), null) == null;
                MarbleFace ui = create(false);
                assert ui.preEnroll() == 0 && ui.remove(1, 0) < 0;
                assert ui.enroll(1, 0, new byte[69], null) < 0;
                assert ui.authenticate(4, 1, null) < 0 && ui.authenticate(4, 0, new Surface()) < 0;
                assert ui.authenticate(1L << 32, 0, null) < 0;
                MarbleFace settings = create(true);
                assert settings.authenticate(1, 0, null) < 0;
                assert settings.getEnrolledFaceIDs(1).length == 0;
                assert settings.getFaceInfo(1, 42) == null && settings.getFaceInfo(42).faceId == 42;
                assert FaceManager.calls == 0;
                break;
            }
            case "challenge": {
                MarbleFace settings = create(true);
                assert settings.preEnroll() == 42L && settings.preEnroll() == 0;
                Handler.expiry.run();
                assert FaceManager.revokes == 1;
                assert settings.enroll(1, -1, new byte[69], null) < 0;
                assert settings.preEnroll() == 42L;
                settings.postEnroll(); settings.postEnroll();
                assert FaceManager.revokes == 2;
                FaceManager.delay = true;
                assert settings.preEnroll() == 0;
                FaceManager.challenge.onGenerateChallengeResult(8, 0, 42L);
                assert FaceManager.revokes == 3;
                break;
            }
            case "enroll": {
                MarbleFace settings = create(true);
                FaceManager.faces.clear();
                Surface preview = new Surface();
                FaceManager.expected = new byte[69];
                assert settings.enroll(11, -1, FaceManager.expected, preview) < 0;
                assert settings.preEnroll() == 42L;
                assert settings.enroll(11, -1, null, preview) < 0;
                assert settings.enroll(11, -1, new byte[68], preview) < 0;
                assert settings.enroll(11, 3, FaceManager.expected, preview) < 0;
                assert settings.enroll(11, -1, FaceManager.expected, preview) == 0;
                assert FaceManager.preview == preview && !FaceManager.cancel.isCanceled();
                FaceManager.enrollment.onEnrollmentProgress(1);
                assert events.isEmpty() && settings.getEnrolledFaceIDs().length == 0;
                FaceManager.faces.add(known);
                FaceManager.enrollment.onEnrollmentProgress(0);
                FaceManager.enrollment.onEnrollmentProgress(0);
                assert events.equals(List.of("11/1/6/42", "11/1/1/0")) && FaceManager.revokes == 1;
                assert settings.enroll(12, -1, FaceManager.expected, preview) < 0;
                break;
            }
            case "cancelEnroll": {
                MarbleFace settings = create(true);
                FaceManager.expected = new byte[69];
                assert settings.preEnroll() == 42L;
                assert settings.enroll(11, -1, FaceManager.expected, null) == 0;
                assert settings.cancelEnroll(10) < 0 && !FaceManager.cancel.isCanceled();
                assert settings.cancelEnroll(11) == 0 && FaceManager.cancel.isCanceled();
                FaceManager.enrollment.onEnrollmentProgress(0);
                assert events.isEmpty() && FaceManager.revokes == 1;
                assert settings.preEnroll() == 42L;
                assert settings.enroll(12, -1, FaceManager.expected, null) == 0;
                FaceManager.enrollment.onEnrollmentProgress(0);
                assert events.equals(List.of("12/1/1/1"));
                assert settings.preEnroll() == 42L;
                assert settings.enroll(13, -1, FaceManager.expected, null) == 0;
                FaceManager.enrollment.onEnrollmentError(2, "");
                assert events.get(1).equals("13/1/1/1");
                break;
            }
            case "remove": {
                MarbleFace settings = create(true);
                assert settings.remove(13, 1, 0) < 0 && settings.remove(13, 99) < 0;
                ActivityManager.current = 1;
                assert settings.remove(13, 0) < 0;
                assert settings.getEnrolledFaceIDs().length == 0;
                ActivityManager.current = 0;
                assert FaceManager.calls == 0 && settings.remove(14, 42) == 0;
                FaceManager.removal.onRemovalSucceeded(known, 0);
                FaceManager.faces.add(known);
                assert settings.remove(15, 0) == 0;
                FaceManager.removal.onRemovalSucceeded(null, 0);
                assert events.equals(List.of("14/3/1/0", "15/3/1/0"));
                break;
            }
            case "auth": {
                MarbleFace ui = create(false);
                assert ui.authenticate(17, 0, null) == 0 && ui.authenticate(18, 0, null) < 0;
                assert events.isEmpty();
                FaceManager.auth.onAuthenticationFailed();
                FaceManager.auth.onAuthenticationSucceeded(matched);
                assert FaceManager.cancel.isCanceled() && events.equals(List.of("17/2/1/3"));
                assert ui.authenticate(18, 0, null) == 0;
                FaceManager.auth.onAuthenticationSucceeded(matched);
                FaceManager.auth.onAuthenticationSucceeded(matched);
                assert events.equals(List.of("17/2/1/3", "18/2/1/0"));
                break;
            }
            case "stale": {
                MarbleFace ui = create(false);
                assert ui.authenticate(1, 0, null) == 0;
                FaceManager.AuthenticationCallback old = FaceManager.auth;
                assert ui.cancelAuthenticate(2) < 0 && !FaceManager.cancel.isCanceled();
                assert ui.cancelAuthenticate(1) == 0 && FaceManager.cancel.isCanceled();
                assert ui.authenticate(1, 0, null) == 0;
                old.onAuthenticationSucceeded(matched);
                ui.release();
                FaceManager.auth.onAuthenticationSucceeded(matched);
                assert events.isEmpty();
                assert ui.authenticate(3, 0, null) == 0;
                ui.setCallback((i,t,c,r) -> {throw new AssertionError();});
                FaceManager.auth.onAuthenticationSucceeded(matched);
                assert events.isEmpty();
                break;
            }
            case "policy": {
                MarbleFace ui = create(false);
                UserManager.unlocked = false;
                assert ui.authenticate(1, 0, null) < 0;
                UserManager.unlocked = true;
                LockPatternUtils.strong = 1;
                assert ui.authenticate(1, 0, null) < 0;
                LockPatternUtils.strong = 0;
                DevicePolicyManager.policy = DevicePolicyManager.KEYGUARD_DISABLE_FACE;
                assert ui.authenticate(1, 0, null) < 0;
                DevicePolicyManager.policy = 0;
                FaceManager.available = false;
                assert ui.authenticate(1, 0, null) < 0 && ui.init() < 0;
                FaceManager.available = true;
                for (int lock : new int[]{1, 2}) {
                    FaceManager.lockout = lock;
                    assert ui.authenticate(1, 0, null) < 0;
                }
                assert FaceManager.calls == 0;
                FaceManager.lockout = 0;
                assert ui.authenticate(1, 0, null) == 0;
                FaceManager.auth.onAuthenticationError(9, "");
                assert events.equals(List.of("1/2/1/8"));
                break;
            }
            case "mismatch": {
                MarbleFace ui = create(false);
                for (int i=0; i<7; i++) {
                    assert ui.authenticate(i, 0, null) == 0;
                    if (i == 3) LockPatternUtils.strong = 1;
                    if (i == 4) FaceManager.lockout = 1;
                    if (i == 5) ActivityManager.current = 1;
                    if (i == 6) FaceManager.faces.clear();
                    FaceManager.auth.onAuthenticationSucceeded(i == 0 ? null : i == 1 ? new AuthenticationResult(known, 1)
                            : i == 2 ? new AuthenticationResult(new Face(77), 0) : matched);
                    LockPatternUtils.strong = FaceManager.lockout = ActivityManager.current = 0;
                }
                assert events.size() == 6;
                for (String event : events) assert event.endsWith("/2/1/1");
                break;
            }
            default: throw new AssertionError(args[0]);
        }
    }
}
