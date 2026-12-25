.class public Lcom/android/server/policy/EasyWakeUpManager;
.super Ljava/lang/Object;

.method private registerBroadcastReceiver()V
    .locals 2
    iget-object v0, p0, Lcom/android/server/policy/EasyWakeUpManager;->mContext:Landroid/content/Context;
    if-nez v0, :register
    return-void
    :register
    new-instance v0, Landroid/content/IntentFilter;
    invoke-direct {v0}, Landroid/content/IntentFilter;-><init>()V
    const-string v1, "com.hihonor.android.cover.STATE"
    invoke-virtual {v0, v1}, Landroid/content/IntentFilter;->addAction(Ljava/lang/String;)V
    const-string v1, "android.intent.action.USER_SWITCHED"
    invoke-virtual {v0, v1}, Landroid/content/IntentFilter;->addAction(Ljava/lang/String;)V
    const-string v1, "android.intent.action.BOOT_COMPLETED"
    invoke-virtual {v0, v1}, Landroid/content/IntentFilter;->addAction(Ljava/lang/String;)V
    iget-object v1, p0, Lcom/android/server/policy/EasyWakeUpManager;->mContext:Landroid/content/Context;
    iget-object p0, p0, Lcom/android/server/policy/EasyWakeUpManager;->mBroadcastReceiver:Landroid/content/BroadcastReceiver;
    invoke-virtual {v1, p0, v0}, Landroid/content/Context;->registerReceiver(Landroid/content/BroadcastReceiver;Landroid/content/IntentFilter;)Landroid/content/Intent;
    return-void
.end method
