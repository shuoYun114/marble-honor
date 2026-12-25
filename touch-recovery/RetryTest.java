package com.android.server.policy;
import android.app.ActivityManager;
import android.content.Context;
import android.os.Handler;
import android.os.HwBinder;
import android.os.HwParcel;
import android.os.IHwBinder;
import android.provider.Settings.Secure;
import java.util.ArrayList;
import java.util.List;

class RetryTest {
    static final Context context = new Context();
    static final Handler handler = new Handler();
    static final List<Integer> sent = new ArrayList<>();
    static int failure;
    static final IHwBinder service = (code, request, reply, flags) -> {
        assert code == 1 && flags == 0;
        assert request.token.equals("vendor.xiaomi.hw.touchfeature" + "@1.0::ITouchFeature");
        assert request.values.size() == 3 && request.values.get(0) == 0 && request.values.get(1) == 14;
        if (failure == 1) throw new Exception();
        reply.status = failure;
        if (failure == 0) sent.add(request.values.get(2));
    };
    static void apply(int flags) { MarbleTouch.apply(context, handler, flags); }
    public static void main(String[] args) {
        Secure.setting = 1;
        apply(-1);
        assert HwBinder.calls == 0;
        apply(1);
        HwBinder.unavailable = true;
        handler.next();
        HwBinder.unavailable = false;
        HwBinder.service = service;
        handler.next();
        assert handler.queue.isEmpty() && sent.equals(List.of(1));
        handler.delays.clear();
        failure = 1;
        int before = HwBinder.calls;
        apply(1);
        failure = 2;
        for (int i = 0; i < 3; i++) handler.next();
        assert handler.delays.equals(List.of(500L, 1000L, 2000L));
        assert HwBinder.calls == before + 4 && HwParcel.live == 0 && handler.queue.isEmpty();
        for (int value : new int[]{0, -1, 2}) {
            apply(1);
            Secure.setting = value;
            before = HwBinder.calls;
            handler.next();
            assert handler.queue.isEmpty() && HwBinder.calls == before;
        }
        Secure.setting = 1;
        apply(1);
        before = HwBinder.calls;
        ActivityManager.current = 10;
        handler.next();
        assert HwBinder.calls == before && handler.queue.isEmpty();
        apply(1);
        Runnable stale = handler.queue.get(0);
        failure = 0;
        apply(0);
        stale.run();
        assert handler.queue.isEmpty() && sent.equals(List.of(1, 0));
        failure = 1;
        apply(1);
        failure = 0;
        Secure.beforeRead = () -> apply(0);
        handler.next();
        Secure.beforeRead = null;
        assert handler.queue.isEmpty() && sent.equals(List.of(1, 0, 0));
        failure = 1;
        apply(0);
        Secure.setting = 0;
        failure = 0;
        handler.next();
        assert handler.queue.isEmpty() && sent.equals(List.of(1, 0, 0, 0));
        apply(3);
        assert sent.get(4) == 1;
        handler.active = false;
        failure = 1;
        apply(1);
        assert handler.queue.isEmpty() && HwParcel.live == 0;
    }
}
