package com.android.server.job;

import android.content.ComponentName;
import android.net.TrafficStats;
import android.os.SystemClock;
import com.android.server.job.controllers.JobStatus;

// 每次执行都有独立的 JobCallback。仅移植其新增字段和下方方法体。
class JobServiceContext {
    static class JobCallback {
        long marbleRx, marbleTx, marbleSince;
        long marbleDownload, marbleUpload;
    }
    JobCallback mRunningCallback = new JobCallback();
    JobStatus mRunningJob;
    long mInitialDownloadedBytesFromSource, mInitialUploadedBytesFromSource;
    long mTransferredDownloadBytes, mTransferredUploadBytes;

    // 只在最低执行保障已结束、系统决定是否续跑时调用。
    private String marbleAvatarStopReason(String reason) {
        JobStatus job = mRunningJob;
        if (reason != null || job == null || job.getJobId() != 1) return reason;
        ComponentName component = job.getServiceComponent();
        if (component == null || !"com.hihonor.magicvoice".equals(component.getPackageName())
                || !"com.hihonor.magicvoice.voiceui.service.BusinessAvatarDownloadService".equals(component.getClassName())
                || job.getNamespace() != null || job.isProxyJob() || job.isRequestedExpeditedJob()
                || job.getJob().isUserInitiated() || job.getJob().isPeriodic()) {
            return null;
        }
        JobCallback sample = mRunningCallback;
        if (sample == null) return null;
        long download = mTransferredDownloadBytes, upload = mTransferredUploadBytes;
        if (job.getWorkCount() != 0 || download < 0 || upload < 0
                || mInitialDownloadedBytesFromSource < 0 || mInitialUploadedBytesFromSource < 0) {
            sample.marbleSince = 0;
            return null;
        }
        int uid = job.getSourceUid();
        long rx, tx;
        try {
            rx = TrafficStats.getUidRxBytes(uid);
            tx = TrafficStats.getUidTxBytes(uid);
        } catch (RuntimeException unavailable) {
            sample.marbleSince = 0;
            return null;
        }
        if (rx < mInitialDownloadedBytesFromSource || tx < mInitialUploadedBytesFromSource
                || (sample.marbleSince != 0 && (rx < sample.marbleRx || tx < sample.marbleTx))) {
            sample.marbleSince = 0;
            return null;
        }
        // 零值同样需要完整窗口。以 0 表示无样本，允许从 elapsedRealtime() == 0 开始计时。
        long now = SystemClock.elapsedRealtime() + 1;
        if (sample.marbleSince == 0 || rx != sample.marbleRx || tx != sample.marbleTx
                || download != sample.marbleDownload || upload != sample.marbleUpload) {
            sample.marbleSince = now;
            sample.marbleRx = rx;
            sample.marbleTx = tx;
            sample.marbleDownload = download;
            sample.marbleUpload = upload;
            return null;
        }
        if (now - sample.marbleSince < 300000L) return null;
        return "avatar job without network progress";
    }
}
