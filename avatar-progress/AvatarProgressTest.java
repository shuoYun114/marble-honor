package com.android.server.job;

import android.net.TrafficStats;
import android.os.SystemClock;
import com.android.server.job.controllers.JobStatus;
import java.lang.reflect.Method;
import java.util.Objects;

class AvatarProgressTest {
    static final String STOP = "avatar job without network progress";
    static final JobServiceContext context = new JobServiceContext();
    static final JobStatus job = new JobStatus();
    static Method method;

    static void check(long time, String expected) throws Exception {
        SystemClock.now = time;
        Object actual = method.invoke(context, new Object[]{null});
        if (!Objects.equals(expected, actual)) throw new AssertionError(time + ": " + expected + " != " + actual);
    }

    static void fullWindow(long start) throws Exception {
        check(start, null);
        check(start + 299999, null);
        check(start + 300000, STOP);
    }

    static void filters() throws Exception {
        if (!"deep doze".equals(method.invoke(context, "deep doze"))) throw new AssertionError();
        job.service.pkg += ".other"; check(1, null); job.service.pkg = "com.hihonor.magicvoice";
        String name = job.service.name;
        job.service.name += "Other"; check(1, null); job.service.name = name;
        job.proxy = true; check(1, null); job.proxy = false;
        job.expedited = true; check(1, null); job.expedited = false;
        job.info.user = true; check(1, null); job.info.user = false;
        job.info.periodic = true; check(1, null); job.info.periodic = false;
        job.id = 2; check(1, null); job.id = 1;
        job.namespace = "other"; check(1, null); job.namespace = null;
        context.mRunningJob = null; check(1, null); context.mRunningJob = job;
        context.mRunningCallback = null; check(1, null);
        if (TrafficStats.reads != 0) throw new AssertionError("无关任务访问了流量统计");
    }

    public static void main(String[] args) throws Exception {
        method = JobServiceContext.class.getDeclaredMethod("marbleAvatarStopReason", String.class);
        method.setAccessible(true);
        context.mRunningJob = job;
        context.mInitialDownloadedBytesFromSource = 10;
        context.mInitialUploadedBytesFromSource = 20;
        TrafficStats.rx = 120;
        TrafficStats.tx = 60;
        switch (args[0]) {
            case "stalled":
                context.mTransferredDownloadBytes = 123;
                context.mTransferredUploadBytes = 456;
                fullWindow(600000);
                context.mRunningCallback = new JobServiceContext.JobCallback();
                fullWindow(1200000);
                if (context.mTransferredDownloadBytes != 123 || context.mTransferredUploadBytes != 456)
                    throw new AssertionError("任务上报被修改");
                break;
            case "work":
                check(600000, null);
                int reads = TrafficStats.reads;
                job.count = 1;
                check(900000, null);
                if (TrafficStats.reads != reads) throw new AssertionError("有工作时访问了流量统计");
                job.count = 0;
                fullWindow(1200000);
                break;
            case "zero":
                TrafficStats.rx = 10;
                TrafficStats.tx = 20;
                fullWindow(0);
                break;
            case "progress":
                check(600000, null);
                TrafficStats.rx++; check(900000, null);
                TrafficStats.tx++; check(1200000, null);
                context.mTransferredDownloadBytes++; check(1500000, null);
                context.mTransferredUploadBytes++; check(1800000, null);
                context.mTransferredDownloadBytes++; check(2100000, null);
                context.mTransferredUploadBytes++; fullWindow(2400000);
                break;
            case "invalid":
                check(600000, null);
                context.mTransferredDownloadBytes = -1; check(900000, null);
                context.mTransferredDownloadBytes = 0; check(1200000, null);
                context.mTransferredUploadBytes = -1; check(1500000, null);
                context.mTransferredUploadBytes = 0; check(1800000, null);
                TrafficStats.unavailable = true; check(2100000, null);
                TrafficStats.unavailable = false; check(2400000, null);
                TrafficStats.rx = -1; check(2700000, null);
                TrafficStats.rx = 120; check(3000000, null);
                TrafficStats.tx = -1; check(3300000, null);
                TrafficStats.tx = 60; check(3600000, null);
                context.mInitialDownloadedBytesFromSource = -1; check(3900000, null);
                context.mInitialDownloadedBytesFromSource = 10; check(4200000, null);
                context.mInitialUploadedBytesFromSource = -1; check(4500000, null);
                context.mInitialUploadedBytesFromSource = 20; check(4800000, null);
                TrafficStats.rx--; check(5100000, null);
                fullWindow(5400000);
                break;
            case "filters": filters(); break;
            default: throw new AssertionError(args[0]);
        }
        if (context.mInitialDownloadedBytesFromSource != 10 || context.mInitialUploadedBytesFromSource != 20)
            throw new AssertionError("系统流量统计基线被修改");
    }
}
