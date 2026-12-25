package com.android.server.job;

import android.net.TrafficStats;
import android.os.SystemClock;
import com.android.server.job.controllers.JobStatus;
import java.lang.reflect.Method;
import java.util.Objects;

class ProgressTest {
    static final JobServiceContext context = new JobServiceContext();
    static final String STOP = "avatar job without network progress";
    static Method method;

    static void check(long time, String expected) throws Exception {
        SystemClock.now = time;
        Object actual = method.invoke(context, new Object[]{null});
        if (!Objects.equals(actual, expected)) throw new AssertionError(time + ": " + expected + " != " + actual);
    }

    public static void main(String[] args) throws Exception {
        method = JobServiceContext.class.getDeclaredMethod("marbleAvatarStopReason", String.class);
        method.setAccessible(true);
        context.mRunningJob = new JobStatus();
        context.mInitialDownloadedBytesFromSource = 10;
        context.mInitialUploadedBytesFromSource = 20;
        TrafficStats.rx = 120;
        TrafficStats.tx = 60;
        check(600000, null);
        check(899999, null);
        check(900000, STOP);
        // 同一上下文重用时，下一次运行不能继承上次的静默窗口。
        context.mRunningCallback = new JobServiceContext.JobCallback();
        check(1800000, null);
        TrafficStats.rx++;
        check(2100000, null);
        TrafficStats.tx++;
        check(2400000, null);
        TrafficStats.unavailable = true;
        check(2700000, null);
        TrafficStats.unavailable = false;
        check(3000000, null);
        TrafficStats.rx = -1;
        check(3300000, null);
        TrafficStats.rx = 121;
        check(3600000, null);
        check(3900000, STOP);
        context.mTransferredUploadBytes = 1;
        check(4200000, null);
        if (context.mInitialDownloadedBytesFromSource != 10 || context.mInitialUploadedBytesFromSource != 20)
            throw new AssertionError("系统流量统计基线被修改");
    }
}
