.method marbleOwner()LAidlResponseHandler$AidlResponseHandlerCallback;
    .locals 1
    iget-object v0, p0, LAidlResponseHandler;->mAidlResponseHandlerCallback:LAidlResponseHandler$AidlResponseHandlerCallback;
    return-object v0
.end method

.method public onSessionClosed()V
    .locals 2
    invoke-virtual {p0}, LAidlResponseHandler;->marbleOwner()LAidlResponseHandler$AidlResponseHandlerCallback;
    move-result-object v0
    instance-of v1, v0, LSensor$1$1;
    if-eqz v1, :fallback
    check-cast v0, LSensor$1$1;
    iget-object v1, p0, LAidlResponseHandler;->mScheduler:LBiometricScheduler;
    invoke-virtual {v1}, LBiometricScheduler;->getHandler()Landroid/os/Handler;
    move-result-object v1
    invoke-virtual {v1, v0}, Landroid/os/Handler;->post(Ljava/lang/Runnable;)Z
    return-void
    :fallback
    invoke-direct {p0}, LAidlResponseHandler;->marbleOriginalSessionClosed()V
    return-void
.end method

.method private synthetic lambda$onError$4(IILcom/android/server/biometrics/sensors/ErrorConsumer;)V
    .locals 2
    invoke-virtual {p0}, LAidlResponseHandler;->marbleOwner()LAidlResponseHandler$AidlResponseHandlerCallback;
    move-result-object v0
    instance-of v1, v0, LSensor$1$1;
    if-eqz v1, :owned
    move-object v1, v0
    check-cast v1, LSensor$1$1;
    invoke-virtual {v1}, LSensor$1$1;->marbleCurrent()LAidlSession;
    move-result-object v1
    if-eqz v1, :done
    :owned
    const/4 v1, 0x1
    if-ne p1, v1, :notify
    # onError 可以推进队列，因此必须先释放旧会话。
    invoke-interface {v0}, LAidlResponseHandler$AidlResponseHandlerCallback;->onHardwareUnavailable()V
    :notify
    invoke-interface {p3, p1, p2}, Lcom/android/server/biometrics/sensors/ErrorConsumer;->onError(II)V
    :done
    return-void
.end method
