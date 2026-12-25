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
import android.os.ServiceManager;
import android.os.SystemProperties;
import android.os.SystemClock;
import android.os.UserManager;
import android.view.Surface;
import com.android.internal.widget.LockPatternUtils;
import hihonor.android.security.facerecognition.FaceRecognizeManagerImpl.FaceRecognitionAbility;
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
    static void startEnroll(MarbleFace s) {
        FaceManager.faces.clear();
        FaceManager.expected = new byte[69];
        assert s.preEnroll() != 0 && s.enroll(5, -1, FaceManager.expected, null) == 0;
    }
    public static void main(String[] args) throws Exception {
        FaceManager.faces.add(known);
        Context.PREFS.clear();
        switch (args[0]) {
            case "scope": {
                ActivityThread.pkg = "other";
                assert MarbleFace.create(new Context(), null) == null;
                MarbleFace ui = create(false);
                assert ui.preEnroll() == 0 && ui.remove(1, 0) < 0 && ui.remove(1, 100, 0) < 0;
                assert ui.enroll(1, 0, new byte[69], null) < 0;
                assert ui.setEnrollInfo(new int[]{0, 0, 100, 100}) < 0;
                assert ui.rename(42, "ui") < 0 && ui.rename(100, 42, "ui") < 0;
                assert ui.authenticate(4, 1, null) < 0 && ui.authenticate(4, 0, new Surface()) < 0;
                assert ui.authenticate(1L << 32, 0, null) < 0;
                MarbleFace settings = create(true);
                assert settings.authenticate(1, 0, null) < 0;
                assert settings.getEnrolledFaceIDs(1).length == 0;
                assert settings.getEnrolledFaceIDs(100).length == 1;
                assert settings.getFaceInfo(1, 42) == null;
                assert settings.getFaceInfo(42).faceId == 42;
                assert settings.getFaceInfo(100, 42).faceId == 42;
                assert settings.setEnrollInfo(null) < 0 && settings.setEnrollInfo(new int[]{1, 2}) < 0;
                assert settings.setEnrollInfo(new int[]{0, 0, 100, 100}) == 0;
                assert FaceManager.calls == 0;
                break;
            }
            case "ability": {
                MarbleFace settings = create(true);
                assert settings.getHardwareSupportType() == 3;
                FaceRecognitionAbility ability = settings.getFaceRecognitionAbility();
                assert ability != null && ability.isFaceRecognitionSupport
                        && ability.faceMode == 1 && ability.secureLevel == 0 && ability.reserve == 0;
                assert settings.getAngleDim() == 1;
                FaceManager.available = false;
                assert settings.getHardwareSupportType() == 0;
                assert settings.getFaceRecognitionAbility() == null;
                assert settings.getAngleDim() == -1;
                FaceManager.available = true;
                break;
            }
            case "failureTracking": {
                MarbleFace ui = create(false);
                assert ui.getTotalAuthFailedTimes() == 0 && ui.getRemainingNum() == 5 && ui.getRemainingTime() == 0L;
                for (int i = 1; i <= 3; i++) {
                    assert ui.authenticate(i, 0, null) == 0;
                    FaceManager.auth.onAuthenticationFailed();
                    assert ui.getTotalAuthFailedTimes() == i && ui.getRemainingNum() == 5 - i;
                }
                // 底层临时锁定优先于本地计数
                FaceManager.lockout = 1;
                assert ui.getTotalAuthFailedTimes() == 5 && ui.getRemainingNum() == 0 && ui.getRemainingTime() == 30000L;
                ui.resetTimeout(); // 锁定时绝不清零
                FaceManager.lockout = 0;
                assert ui.getTotalAuthFailedTimes() == 0 && ui.getRemainingNum() == 5 && ui.getRemainingTime() == 0L;
                // 永久锁定返回 5 次上限与 0L（需密码解锁）
                FaceManager.lockout = 2;
                assert ui.getTotalAuthFailedTimes() == 5 && ui.getRemainingNum() == 0 && ui.getRemainingTime() == 0L;
                FaceManager.lockout = 0;
                // 未锁定时认证成功归零
                assert ui.authenticate(10, 0, null) == 0;
                FaceManager.auth.onAuthenticationSucceeded(matched);
                assert ui.getTotalAuthFailedTimes() == 0 && ui.getRemainingNum() == 5;
                // 非机主不能 resetTimeout
                assert ui.authenticate(11, 0, null) == 0;
                FaceManager.auth.onAuthenticationFailed();
                ActivityManager.current = 1;
                ui.resetTimeout();
                ActivityManager.current = 0;
                assert ui.getTotalAuthFailedTimes() == 1;
                ui.resetTimeout();
                assert ui.getTotalAuthFailedTimes() == 0;
                break;
            }
            case "rename": {
                MarbleFace settings = create(true);
                assert settings.rename(42, null) < 0 && settings.rename(42, "   ") < 0;
                assert settings.rename(42, "x".repeat(65)) < 0;
                assert settings.rename(99, "missing") < 0 && settings.rename(1, 42, "child") < 0;
                KeyguardManager.locked = true;
                assert settings.rename(42, "locked") < 0;
                KeyguardManager.locked = false;
                ActivityManager.current = 1;
                assert settings.rename(42, "otherUser") < 0;
                ActivityManager.current = 0;
                assert settings.rename(42, "  我的正脸  ") == 0;
                assert settings.getFaceInfo(42).name.equals("我的正脸");
                assert settings.rename(100, 42, "主面容") == 0;
                assert settings.getFaceInfo(100, 42).name.equals("主面容");
                // 删除单张人脸后同步清理对应名称
                assert settings.remove(21, 100, 42) == 0;
                FaceManager.removal.onRemovalSucceeded(known, 0);
                FaceManager.faces.add(known);
                assert !settings.getFaceInfo(42).name.equals("主面容");
                // 删除全部后清空名称缓存
                assert settings.rename(42, "临时名") == 0;
                assert settings.remove(22, 100, 0) == 0;
                FaceManager.removal.onRemovalSucceeded(null, 0);
                FaceManager.faces.add(known);
                assert !settings.getFaceInfo(42).name.equals("临时名");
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
            case "removeNotice":
            case "removeFailure":
            case "removeReenroll":
            case "removeTimeout": {
                MarbleFace s = create(true);
                assert s.remove(1, 100, 0) == 0 && events.isEmpty();
                FaceManager.RemovalCallback old = FaceManager.removal;
                old.onRemovalSucceeded(known, 1);
                assert events.isEmpty() && s.remove(2, 0) < 0;
                if (args[0].equals("removeFailure")) old.onRemovalError(null, 2, "");
                if (args[0].equals("removeReenroll")) FaceManager.faces.add(known);
                if (args[0].equals("removeTimeout")) { assert Handler.timeout != null; Handler.timeout.run(); }
                old.onRemovalSucceeded(null, 0);
                old.onRemovalSucceeded(null, 0);
                old.onRemovalError(null, 7, "");
                int result = args[0].equals("removeNotice") ? 0 : args[0].equals("removeTimeout") ? 4 : 1;
                assert events.equals(List.of("1/3/1/" + result));
                assert s.remove(1, 0) == 0;
                old.onRemovalSucceeded(null, 0);
                assert events.size() == 1;
                FaceManager.removal.onRemovalSucceeded(null, 0);
                assert events.get(1).equals("1/3/1/0");
                break;
            }
            case "consumer": {
                MarbleFace ui = create(false);
                ui.setCallback((i,t,c,r) -> { throw new IllegalStateException(); });
                assert ui.authenticate(4, 0, null) == 0;
                FaceManager.auth.onAuthenticationFailed();
                assert FaceManager.cancel.isCanceled() && ui.authenticate(5, 0, null) == 0;
                break;
            }
            case "releaseInId":
            case "replaceInId":
            case "throwInId": {
                MarbleFace s = create(true);
                s.setCallback((i,t,c,r) -> {
                    events.add(c + "/" + r);
                    if (c == 6) {
                        if (args[0].equals("releaseInId")) s.release();
                        if (args[0].equals("replaceInId")) s.setCallback((a,b,d,e) -> { throw new AssertionError(); });
                        if (args[0].equals("throwInId")) throw new IllegalStateException();
                    }
                });
                startEnroll(s);
                FaceManager.faces.add(known);
                FaceManager.enrollment.onEnrollmentProgress(0);
                assert events.equals(List.of("6/42", "1/0")) && FaceManager.revokes == 1;
                break;
            }
            case "reenter": {
                MarbleFace ui = create(false);
                ui.setCallback((i,t,c,r) -> {
                    assert !Thread.holdsLock(ui);
                    events.add("" + i);
                    if (i == 1) {
                        FaceManager.syncError = false;
                        assert ui.authenticate(2, 0, null) == 0;
                    }
                });
                FaceManager.syncError = true;
                assert ui.authenticate(1, 0, null) == 0 && !FaceManager.cancel.isCanceled();
                FaceManager.auth.onAuthenticationFailed();
                assert events.equals(List.of("1", "2"));
                break;
            }
            case "weak":
            case "five":
            case "fallback": {
                SystemProperties.weak = args[0].equals("weak");
                SystemProperties.denied = args[0].equals("fallback");
                int limit = SystemProperties.weak ? 3 : 5;
                MarbleFace ui = create(false);
                for (int i=1; i<=limit; i++) {
                    assert ui.authenticate(i, 0, null) == 0;
                    FaceManager.auth.onAuthenticationFailed();
                    assert ui.getTotalAuthFailedTimes() == i && ui.getRemainingNum() == limit-i;
                }
                assert ui.authenticate(9, 0, null) == -1;
                FaceManager.lockout = 1;
                assert ui.getRemainingNum() == 0;
                SystemClock.now += 30000;
                FaceManager.lockout = 0;
                assert ui.getRemainingNum() == limit && ui.getTotalAuthFailedTimes() == 0;
                assert ui.authenticate(9, 0, null) == 0;
                break;
            }
            case "clock": {
                MarbleFace ui = create(false);
                FaceManager.lockout = 1;
                assert ui.getRemainingTime() == 30000;
                SystemClock.now += 12345;
                assert ui.getRemainingTime() == 17655;
                SystemClock.now += 17655;
                assert ui.getRemainingTime() == 0 && ui.authenticate(1, 0, null) == -1;
                FaceManager.lockout = 0;
                assert ui.getRemainingTime() == 0 && ui.getRemainingNum() == 5;
                FaceManager.lockout = 2;
                assert ui.getRemainingTime() == 0 && ui.getTotalAuthFailedTimes() == 5;
                FaceManager.lockout = 0;
                assert ui.authenticate(2, 0, null) == 0;
                break;
            }
            case "cold": {
                MarbleFace ui = create(false);
                UserManager.unlocked = false;
                assert ui.getTotalAuthFailedTimes() == 0 && ui.getRemainingNum() == 0;
                assert ui.authenticate(1, 0, null) == -1;
                UserManager.unlocked = true;
                assert ui.getRemainingNum() == 5;
                break;
            }
            case "communication": {
                MarbleFace ui = create(false);
                FaceManager.interrupted = true;
                assert ui.getLockoutMode() != 0 && ui.getTotalAuthFailedTimes() == 0;
                assert ui.authenticate(1, 0, null) == -1;
                FaceManager.interrupted = false;
                assert ui.authenticate(1, 0, null) == 0;
                FaceManager.interrupted = true;
                FaceManager.auth.onAuthenticationSucceeded(matched);
                assert events.equals(List.of("1/2/1/1"));
                break;
            }
            case "death": {
                MarbleFace ui = create(false);
                ServiceManager.face.alive = false;
                assert ui.init() == -1 && ui.authenticate(1, 0, null) == -1;
                ServiceManager.face = new ServiceManager.Endpoint();
                assert ui.init() == 0 && FaceManager.instances == 2;
                ServiceManager.face = new ServiceManager.Endpoint();
                assert ui.init() == 0 && FaceManager.instances == 3;
                FaceManager.available = false;
                assert ui.init() == -1 && ui.getTotalAuthFailedTimes() == 0;
                FaceManager.available = true;
                assert ui.authenticate(2, 0, null) == 0;
                break;
            }
            case "noService": {
                ActivityThread.pkg = "com.android.settings";
                ServiceManager.face = null;
                MarbleFace s = MarbleFace.create(new Context(), null);
                assert s != null && s.init() == -1 && s.getTotalAuthFailedTimes() == 0;
                ServiceManager.face = new ServiceManager.Endpoint();
                assert s.init() == 0;
                break;
            }
            case "authTimeout": {
                MarbleFace ui = create(false);
                assert ui.authenticate(1, 0, null) == 0;
                FaceManager.AuthenticationCallback old = FaceManager.auth;
                Runnable expiry = Handler.timeout;
                assert expiry != null;
                expiry.run();
                assert FaceManager.cancel.isCanceled() && events.equals(List.of("1/2/1/4"));
                assert ui.authenticate(1, 0, null) == 0;
                expiry.run(); old.onAuthenticationSucceeded(matched);
                assert events.size() == 1 && !FaceManager.cancel.isCanceled();
                FaceManager.auth.onAuthenticationFailed();
                assert events.get(1).equals("1/2/1/3");
                break;
            }
            case "enrollTimeout": {
                MarbleFace s = create(true);
                startEnroll(s);
                FaceManager.EnrollmentCallback old = FaceManager.enrollment;
                assert Handler.timeout != null;
                Handler.timeout.run();
                assert FaceManager.cancel.isCanceled() && FaceManager.revokes == 1;
                startEnroll(s);
                FaceManager.faces.add(known);
                old.onEnrollmentProgress(0);
                assert FaceManager.revokes == 1 && events.equals(List.of("5/1/1/4"));
                FaceManager.enrollment.onEnrollmentProgress(0);
                assert FaceManager.revokes == 2 && events.size() == 3;
                break;
            }
            case "ignoreReturn": {
                MarbleFace ui = create(false);
                boolean[] inAuth = {true};
                ui.setCallback((i,t,c,r) -> {
                    assert !Thread.holdsLock(ui) && t == 2 && c == 1;
                    inAuth[0] = false;
                    events.add(i + "/" + r);
                });
                for (int i=1; i<=4; i++) {
                    inAuth[0] = true;
                    FaceManager.lockout = i == 1 ? 2 : 0;
                    FaceManager.available = i != 2;
                    KeyguardManager.locked = i != 3;
                    FaceManager.throwAuth = i == 4;
                    ui.authenticate(i, 0, null);
                    Handler.drain();
                    assert !inAuth[0] && events.size() == i;
                }
                assert events.equals(List.of("1/8", "2/1", "3/1", "4/1"));
                FaceManager.throwAuth = false;
                FaceManager.available = false;
                assert ui.authenticate(5, 0, null) == -1;
                FaceManager.available = true;
                assert ui.authenticate(6, 0, null) == 0 && ui.authenticate(7, 0, null) == -1;
                Handler.drain();
                assert events.size() == 4;
                FaceManager.auth.onAuthenticationFailed();
                assert events.get(4).equals("6/3");
                break;
            }
            case "lateRemoval":
            case "lateTimeout":
            case "commit": {
                MarbleFace s = create(true);
                assert s.rename(42, "旧名") == 0 && s.remove(4, 42) == 0;
                if (args[0].equals("lateRemoval")) s.release();
                if (args[0].equals("lateTimeout")) { assert Handler.timeout != null; Handler.timeout.run(); }
                Context.failCommit = args[0].equals("commit");
                FaceManager.removal.onRemovalSucceeded(known, 0);
                FaceManager.faces.add(known);
                if (Context.failCommit) {
                    assert !s.getFaceInfo(42).name.equals("旧名") && s.rename(42,"新名") == -1;
                    Context.failCommit = false;
                    assert !create(true).getFaceInfo(42).name.equals("旧名");
                    assert Context.PREFS.values().stream().allMatch(java.util.Map::isEmpty);
                } else assert s.getFaceInfo(42).name.equals("旧名");
                break;
            }
            case "reuse": {
                MarbleFace s = create(true);
                assert s.rename(42, "旧名") == 0;
                startEnroll(s);
                FaceManager.faces.add(known);
                FaceManager.enrollment.onEnrollmentProgress(0);
                assert !s.getFaceInfo(42).name.equals("旧名");
                break;
            }
            case "names": {
                MarbleFace a = create(true), b = create(true);
                FaceManager.faces.add(new Face(43));
                java.util.concurrent.FutureTask<Void> task = new java.util.concurrent.FutureTask<>(() -> {
                    for (int i=0; i<2000; i++) assert a.rename(42, "甲" + i) == 0;
                    return null;
                });
                new Thread(task).start();
                for (int i=0; i<2000; i++) assert b.rename(43, "乙" + i) == 0;
                task.get();
                assert !Context.overlap && b.getFaceInfo(42).name.equals("甲1999") && a.getFaceInfo(43).name.equals("乙1999");
                break;
            }
            case "roi": {
                MarbleFace s = create(true);
                for (int[] rect : new int[][]{{0,0,1},{0,0,1,1,2},{-1,0,1,1},{0,-1,1,1},
                        {2,0,1,1},{0,2,1,1},{1,0,1,1},{0,1,1,1}}) assert s.setEnrollInfo(rect) == -1;
                assert s.setEnrollInfo(new int[]{0,0,1,1}) == 0;
                break;
            }
            case "lockCallback": {
                MarbleFace ui = create(false);
                assert ui.authenticate(1, 0, null) == 0;
                FaceManager.auth.onAuthenticationFailed();
                assert ui.authenticate(2, 0, null) == 0;
                FaceManager.lockout = 1;
                FaceManager.auth.onAuthenticationError(7, "");
                SystemClock.now += 9000;
                assert ui.getRemainingTime() == 21000;
                FaceManager.lockout = 0;
                assert ui.getTotalAuthFailedTimes() == 0 && ui.getRemainingNum() == 5;
                break;
            }
            case "lateService": {
                MarbleFace ui = create(false);
                assert ui.authenticate(1, 0, null) == 0;
                ServiceManager.face = new ServiceManager.Endpoint();
                FaceManager.auth.onAuthenticationSucceeded(matched);
                assert events.equals(List.of("1/2/1/1"));
                assert ui.authenticate(2, 0, null) == 0;
                break;
            }
            case "syncThrow": {
                MarbleFace ui = create(false);
                FaceManager.syncError = FaceManager.throwAuth = true;
                assert ui.authenticate(1, 0, null) == -1;
                Handler.drain();
                assert events.equals(List.of("1/2/1/1"));
                break;
            }
            case "transientList": {
                MarbleFace s = create(true);
                assert s.remove(6, 0) == 0;
                FaceManager.faces.add(known);
                FaceManager.emptyOnNextQuery = true;
                FaceManager.removal.onRemovalSucceeded(null, 0);
                assert events.equals(List.of("6/3/1/1"));
                break;
            }
            case "credentialReset": {
                MarbleFace ui = create(false);
                for (int i=0; i<5; i++) {
                    assert ui.authenticate(i, 0, null) == 0;
                    FaceManager.auth.onAuthenticationFailed();
                }
                assert ui.getRemainingNum() == 0;
                FaceManager.interrupted = true;
                ui.resetTimeout();
                FaceManager.interrupted = false;
                assert ui.getRemainingNum() == 0;
                ui.resetTimeout();
                assert ui.getRemainingNum() == 5 && ui.authenticate(6, 0, null) == 0;
                break;
            }
            default: throw new AssertionError(args[0]);
        }
    }
}
