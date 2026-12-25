.class public Lcom/android/server/policy/EasyWakeUpManager;
.super Ljava/lang/Object;

.method private registerAutoCloseService()V
    .locals 6
    invoke-direct {p0}, Lcom/android/server/policy/EasyWakeUpManager;->isSupportDoubleClickAutoClose()Z
    move-result v5
    iput-boolean v5, p0, Lcom/android/server/policy/EasyWakeUpManager;->mIsSupportDoubleClickAutoClose:Z
    new-instance v0, Lcom/android/server/policy/EasyWakeUpManager$4;
    iget-object v1, p0, Lcom/android/server/policy/EasyWakeUpManager;->mHandler:Landroid/os/Handler;
    invoke-direct {v0, p0, v1}, Lcom/android/server/policy/EasyWakeUpManager$4;-><init>(Lcom/android/server/policy/EasyWakeUpManager;Landroid/os/Handler;)V
    iget-object v1, p0, Lcom/android/server/policy/EasyWakeUpManager;->mContext:Landroid/content/Context;
    invoke-virtual {v1}, Landroid/content/Context;->getContentResolver()Landroid/content/ContentResolver;
    move-result-object v1
    const/4 v2, 0x1
    const/4 v3, -0x1
    const-string/jumbo v4, "wakeup_double_switch_state"
    invoke-static {v4}, Landroid/provider/Settings$Secure;->getUriFor(Ljava/lang/String;)Landroid/net/Uri;
    move-result-object v4
    invoke-virtual {v1, v4, v2, v0, v3}, Landroid/content/ContentResolver;->registerContentObserver(Landroid/net/Uri;ZLandroid/database/ContentObserver;I)V
    if-eqz v5, :done
    const/4 v4, 0x0
    invoke-direct {p0, v2, v4}, Lcom/android/server/policy/EasyWakeUpManager;->startCountdownIfPossible(ZZ)V
    const-string v4, "double_click_auto_close"
    invoke-static {v4}, Landroid/provider/Settings$Secure;->getUriFor(Ljava/lang/String;)Landroid/net/Uri;
    move-result-object v4
    invoke-virtual {v1, v4, v2, v0, v3}, Landroid/content/ContentResolver;->registerContentObserver(Landroid/net/Uri;ZLandroid/database/ContentObserver;I)V
    :done
    return-void
.end method
