package com.android.server.job;

import android.net.TrafficStats;
import com.android.server.job.controllers.JobStatus;
import java.lang.reflect.Method;
import java.util.Objects;

class AvatarTest {
    private static final JobServiceContext context = new JobServiceContext();
    private static final Method method;
    static {
        try {
            method = JobServiceContext.class.getDeclaredMethod("marbleAvatarStopReason", String.class);
            method.setAccessible(true);
        } catch (ReflectiveOperationException e) { throw new AssertionError(e); }
    }

    static void check(String reason, String expected) throws Exception {
        Object actual = method.invoke(context, reason);
        if (!Objects.equals(actual, expected)) throw new AssertionError(expected + " != " + actual);
    }

    public static void main(String[] args) throws Exception {
        JobStatus job = new JobStatus();
        context.mRunningJob = job;
        TrafficStats.rx = context.mInitialDownloadedBytesFromSource = 1234;
        TrafficStats.tx = context.mInitialUploadedBytesFromSource = 321;
        check("deep doze", "deep doze");
        job.service.pkg = "other"; check(null, null); job.service.pkg = "com.hihonor.magicvoice";
        String name = job.service.name;
        job.service.name += "Other"; check(null, null); job.service.name = name;
        job.proxy = true; check(null, null); job.proxy = false;
        job.expedited = true; check(null, null); job.expedited = false;
        job.info.user = true; check(null, null); job.info.user = false;
        job.info.periodic = true; check(null, null); job.info.periodic = false;
        job.id = 2; check(null, null); job.id = 1;
        job.count = 1; check(null, null); job.count = 0;
        job.namespace = "other"; check(null, null); job.namespace = null;
        context.mRunningJob = null; check(null, null); context.mRunningJob = job;
        context.mTransferredDownloadBytes = 1; check(null, null); context.mTransferredDownloadBytes = 0;
        context.mTransferredUploadBytes = 1; check(null, null); context.mTransferredUploadBytes = 0;
        context.mInitialUploadedBytesFromSource = -1; check(null, null); context.mInitialUploadedBytesFromSource = 321;
        context.mInitialDownloadedBytesFromSource = -1; check(null, null); context.mInitialDownloadedBytesFromSource = 1234;
        if (TrafficStats.reads != 0) throw new AssertionError("无关任务访问了流量统计");
        TrafficStats.rx++; check(null, null); TrafficStats.rx--;
        TrafficStats.tx++; check(null, null); TrafficStats.tx--;
        TrafficStats.unavailable = true; check(null, null); TrafficStats.unavailable = false;
        TrafficStats.rx = -1; check(null, null); TrafficStats.rx = 1234;
        check(null, "avatar job without network progress");
    }
}
