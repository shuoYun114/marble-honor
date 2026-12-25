# 只消费触发失败切换的队首。后续请求仍由原调度器处理。
.method private static marbleAbort(LBiometricScheduler;LBaseClientMonitor;Z)V
    .locals 1
    if-nez p2, :done
    instance-of v0, p1, LFaceStartUserClient;
    if-nez v0, :abort
    instance-of v0, p1, LFaceStopUserClient;
    if-eqz v0, :done
    :abort
    iget-object v0, p0, LBiometricScheduler;->mPendingOperations:Ljava/util/Deque;
    invoke-interface {v0}, Ljava/util/Deque;->poll()Ljava/lang/Object;
    move-result-object v0
    if-eqz v0, :done
    check-cast v0, LBiometricSchedulerOperation;
    invoke-virtual {v0}, LBiometricSchedulerOperation;->abort()V
    :done
    return-void
.end method
