.class public Lcom/android/server/policy/EasyWakeUpManager;
.super Ljava/lang/Object;

.method public setGestureValue(Ljava/lang/String;I)V
    .locals 2
    iget-object v0, p0, Lcom/android/server/policy/EasyWakeUpManager;->mContext:Landroid/content/Context;
    iget-object v1, p0, Lcom/android/server/policy/EasyWakeUpManager;->mHandler:Landroid/os/Handler;
    invoke-static {v0, v1, p2}, Lcom/android/server/policy/MarbleTouch;->apply(Landroid/content/Context;Landroid/os/Handler;I)V
    return-void
.end method
