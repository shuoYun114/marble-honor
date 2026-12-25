# 会话回调由人脸调度器的 Handler 串行处理，按回调对象区分同一用户的两次会话。
.method marbleCurrent()LAidlSession;
    .locals 2
    iget-object v0, p0, LSensor$1$1;->this$1:LSensor$1;
    iget-object v0, v0, LSensor$1;->this$0:LSensor;
    iget-object v0, v0, LSensor;->mCurrentSession:LAidlSession;
    if-eqz v0, :stale
    invoke-virtual {v0}, LAidlSession;->getHalSessionCallback()LAidlResponseHandler;
    move-result-object v1
    invoke-virtual {v1}, LAidlResponseHandler;->marbleOwner()LAidlResponseHandler$AidlResponseHandlerCallback;
    move-result-object v1
    if-ne p0, v1, :stale
    return-object v0
    :stale
    const/4 v0, 0x0
    return-object v0
.end method

.method public onHardwareUnavailable()V
    .locals 3
    invoke-virtual {p0}, LSensor$1$1;->marbleCurrent()LAidlSession;
    move-result-object v0
    if-eqz v0, :done
    iget-object v1, p0, LSensor$1$1;->this$1:LSensor$1;
    iget-object v1, v1, LSensor$1;->this$0:LSensor;
    invoke-static {v1}, LSensor;->-$$Nest$fgetmScheduler(LSensor;)LBiometricScheduler;
    move-result-object v2
    invoke-virtual {v2}, LBiometricScheduler;->getStopUserClient()LStopUserClient;
    move-result-object v2
    if-nez v2, :done

    const-string v2, "Face session: HAL returned HW_UNAVAILABLE"
    const-string p0, "Sensor"
    invoke-static {p0, v2}, Landroid/util/Slog;->w(Ljava/lang/String;Ljava/lang/String;)I
    invoke-virtual {v0}, LAidlSession;->getSession()Landroid/hardware/biometrics/face/ISession;
    move-result-object v0
    :try_close
    invoke-interface {v0}, Landroid/hardware/biometrics/face/ISession;->close()V
    :end_close
    .catch Landroid/os/RemoteException; {:try_close .. :end_close} :close_failed
    .catch Ljava/lang/RuntimeException; {:try_close .. :end_close} :close_failed
    goto :clear

    :close_failed
    move-exception v0
    const-string v2, "Face session: HAL close failed"
    invoke-static {p0, v2}, Landroid/util/Slog;->w(Ljava/lang/String;Ljava/lang/String;)I
    :clear
    const/4 v0, 0x0
    iput-object v0, v1, LSensor;->mCurrentSession:LAidlSession;
    :done
    return-void
.end method

# 正常 StopUser 的确认交给原调度器处理。旧会话迟到的确认不能结束新会话。
.method public run()V
    .locals 2
    invoke-virtual {p0}, LSensor$1$1;->marbleCurrent()LAidlSession;
    move-result-object v0
    if-eqz v0, :done
    iget-object v0, p0, LSensor$1$1;->this$1:LSensor$1;
    iget-object v0, v0, LSensor$1;->this$0:LSensor;
    invoke-static {v0}, LSensor;->-$$Nest$fgetmScheduler(LSensor;)LBiometricScheduler;
    move-result-object v1
    invoke-virtual {v1}, LBiometricScheduler;->getStopUserClient()LStopUserClient;
    move-result-object v0
    if-eqz v0, :done
    invoke-virtual {v1}, LBiometricScheduler;->onUserStopped()V
    :done
    return-void
.end method
