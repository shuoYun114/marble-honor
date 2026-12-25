package com.android.server.policy;

import android.content.Context;
import android.os.Handler;
import android.os.PowerManager;
import android.view.KeyEvent;

// 只核对交给真实策略的参数，不用桩冒充真机亮屏。
public class EasyWakeUpManager {
    public static int calls;
    public static boolean fail;
    public static EasyWakeUpManager getInstance(Context context, Handler handler) {
        assert context != null;
        return new EasyWakeUpManager();
    }
    public boolean handleWakeUpKey(KeyEvent event, int reason) {
        assert event.action == KeyEvent.ACTION_DOWN && event.code == 131 && reason == -1;
        assert PowerManager.held == 1 && !PowerManager.interactive;
        calls++;
        if (fail) throw new IllegalStateException();
        return true;
    }
}
