package com.android.server.job;

import android.content.ComponentName;
import android.net.TrafficStats;
import com.android.server.job.controllers.JobStatus;

// 仅移植 marbleAvatarStopReason 的方法体；这些声明用于宿主编译和单测。
class JobServiceContext {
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
                || job.getJob().isUserInitiated() || job.getJob().isPeriodic() || job.getWorkCount() != 0) {
            return null;
        }
        // 只处理从启动起完全没有收发的情况。其他同 UID 流量也视为可能正在传输。
        if (mTransferredDownloadBytes != 0 || mTransferredUploadBytes != 0
                || mInitialDownloadedBytesFromSource < 0 || mInitialUploadedBytesFromSource < 0) return null;
        int uid = job.getSourceUid();
        try {
            if (TrafficStats.getUidRxBytes(uid) != mInitialDownloadedBytesFromSource
                    || TrafficStats.getUidTxBytes(uid) != mInitialUploadedBytesFromSource) return null;
        } catch (RuntimeException unavailable) {
            return null;
        }
        return "avatar job without network progress";
    }
}
