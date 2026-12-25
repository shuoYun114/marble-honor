package com.android.server.job.controllers;

import android.app.job.JobInfo;
import android.content.ComponentName;

public class JobStatus {
    public boolean proxy, expedited;
    public int id = 1, count;
    public String namespace;
    public ComponentName service = new ComponentName();
    public JobInfo info = new JobInfo();
    public int getJobId() { return id; }
    public int getSourceUid() { return 10083; }
    public int getWorkCount() { return count; }
    public String getNamespace() { return namespace; }
    public boolean isProxyJob() { return proxy; }
    public boolean isRequestedExpeditedJob() { return expedited; }
    public ComponentName getServiceComponent() { return service; }
    public JobInfo getJob() { return info; }
}
