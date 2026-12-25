.class final Lcom/android/server/lights/MarbleLightQueue;
.super Ljava/lang/Object;

# 仅串行主背光的采样发布、用户切换与写库开关。映射、驱动及 Settings 写入不在锁内。
.method static submit(Lcom/android/server/lights/LightsService;FZ)V
    .locals 2
    const-class v0, Lcom/android/server/lights/MarbleLightQueue;
    monitor-enter v0
    :start
    iput p1, p0, Lcom/android/server/lights/LightsService;->mLcdBrightness:F
    invoke-virtual {p0, p2}, Lcom/android/server/lights/AbsLightsService;->sendUpdateaAutoBrightnessDbMsg(Z)V
    monitor-exit v0
    :end
    return-void
    :failure
    move-exception v1
    monitor-exit v0
    throw v1
    .catchall {:start .. :end} :failure
.end method

.method static switchUser(Lcom/android/server/lights/LightsService;I)V
    .locals 2
    const-class v0, Lcom/android/server/lights/MarbleLightQueue;
    monitor-enter v0
    :start
    invoke-virtual {p0, p1}, Lcom/android/server/lights/AbsLightsService;->updateCurrentUserId(I)V
    monitor-exit v0
    :end
    return-void
    :failure
    move-exception v1
    monitor-exit v0
    throw v1
    .catchall {:start .. :end} :failure
.end method

.method static enable(Lcom/android/server/lights/LightsService;Z)V
    .locals 2
    const-class v0, Lcom/android/server/lights/MarbleLightQueue;
    monitor-enter v0
    :start
    iput-boolean p1, p0, Lcom/android/server/lights/LightsService;->mWriteAutoBrightnessDbEnable:Z
    if-eqz p1, :done
    invoke-virtual {p0}, Lcom/android/server/lights/AbsLightsService;->sendUpdateaAutoBrightnessDbMsg()V
    :done
    monitor-exit v0
    :end
    return-void
    :failure
    move-exception v1
    monitor-exit v0
    throw v1
    .catchall {:start .. :end} :failure
.end method
