.class public Lcom/android/server/policy/EasyWakeUpManager;
.super Ljava/lang/Object;

# 该桥接方法只由开关观察者调用；不从通知中接收手势值。
.method static synthetic -$$Nest$mstartCountdownIfPossible(Lcom/android/server/policy/EasyWakeUpManager;ZZ)V
    .locals 4
    iget-object v0, p0, Lcom/android/server/policy/EasyWakeUpManager;->mContext:Landroid/content/Context;
    invoke-virtual {v0}, Landroid/content/Context;->getContentResolver()Landroid/content/ContentResolver;
    move-result-object v0
    const-string/jumbo v1, "wakeup_double_switch_state"
    const/4 v2, -0x1
    const/4 v3, -0x2
    invoke-static {v0, v1, v2, v3}, Landroid/provider/Settings$Secure;->getIntForUser(Landroid/content/ContentResolver;Ljava/lang/String;II)I
    move-result v0
    if-ltz v0, :countdown
    const/4 v2, 0x1
    if-gt v0, v2, :countdown
    invoke-static {}, Lcom/android/server/policy/EasyWakeUpXmlParse;->getDriverGesturePath()Ljava/lang/String;
    move-result-object v1
    invoke-virtual {p0, v1, v0}, Lcom/android/server/policy/EasyWakeUpManager;->setGestureValue(Ljava/lang/String;I)V
    :countdown
    iget-boolean v0, p0, Lcom/android/server/policy/EasyWakeUpManager;->mIsSupportDoubleClickAutoClose:Z
    if-eqz v0, :done
    invoke-direct {p0, p1, p2}, Lcom/android/server/policy/EasyWakeUpManager;->startCountdownIfPossible(ZZ)V
    :done
    return-void
.end method
