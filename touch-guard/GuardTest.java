package com.android.server.policy;

import android.app.ActivityManager;
import android.content.Context;
import android.os.Handler;
import android.os.HwBinder;
import android.os.HwParcel;
import android.provider.Settings.Secure;
import java.util.ArrayList;
import java.util.List;

class GuardTest {
    public static void main(String[] args) {
        String mode = args[0];
        boolean old = args[1].equals("old");
        Context context = new Context();
        Handler handler = new Handler();
        List<Integer> sent = new ArrayList<>();
        Secure.setting = 1;
        MarbleTouch.apply(context, handler, 1);
        assert handler.queue.size() == 1 && HwBinder.calls == 1;
        HwBinder.service = (code, request, reply, flags) -> {
            sent.add(request.values.get(2));
            reply.status = 0;
        };
        switch (mode) {
            case "switch": Secure.beforeRead = () -> ActivityManager.current = 10; break;
            case "supersede": Secure.beforeRead = () -> {
                MarbleTouch.apply(context, handler, 0);
                throw new IllegalStateException();
            }; break;
            default: Secure.beforeRead = () -> { throw new IllegalStateException(); };
        }
        handler.next();
        if (mode.equals("switch")) {
            assert sent.equals(old ? List.of(1) : List.of());
        } else if (mode.equals("supersede")) {
            assert sent.equals(List.of(0));
        } else if (old) {
            assert handler.queue.isEmpty() && sent.isEmpty();
        } else {
            assert sent.isEmpty() && handler.queue.size() == 1;
            if (!mode.equals("persistent")) Secure.beforeRead = null;
            if (mode.equals("cancel")) Secure.setting = 0;
            handler.next();
            if (mode.equals("persistent")) {
                handler.next();
                assert handler.delays.equals(List.of(500L, 1000L, 2000L));
            }
            assert sent.equals(mode.equals("recover") ? List.of(1) : List.of());
        }
        assert handler.queue.isEmpty() && HwParcel.live == 0;
    }
}
