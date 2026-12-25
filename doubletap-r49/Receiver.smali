.class Lcom/android/server/policy/EasyWakeUpManager$1;
.super Landroid/content/BroadcastReceiver;

.method public onReceive(Landroid/content/Context;Landroid/content/Intent;)V
    .locals 3
    const-string v2, "EasyWakeUpManager"
    if-nez p2, :action
    const-string/jumbo v1, "onReceive, the intent is null!"
    invoke-static {v2, v1}, Landroid/util/Log;->w(Ljava/lang/String;Ljava/lang/String;)I
    return-void
    :action
    invoke-virtual {p2}, Landroid/content/Intent;->getAction()Ljava/lang/String;
    move-result-object v0
    const-string v1, "android.intent.action.BOOT_COMPLETED"
    invoke-virtual {v1, v0}, Ljava/lang/Object;->equals(Ljava/lang/Object;)Z
    move-result v1
    if-eqz v1, :cover
    # 只重放前台用户明确设置的开关。忽略广播附带的数据，不重置自动关闭期限。
    if-eqz p1, :done
    invoke-virtual {p1}, Landroid/content/Context;->getContentResolver()Landroid/content/ContentResolver;
    move-result-object v0
    const-string/jumbo v1, "wakeup_double_switch_state"
    const/4 v2, -0x1
    const/4 p2, -0x2
    invoke-static {v0, v1, v2, p2}, Landroid/provider/Settings$Secure;->getIntForUser(Landroid/content/ContentResolver;Ljava/lang/String;II)I
    move-result v0
    if-ltz v0, :done
    const/4 v1, 0x1
    if-gt v0, v1, :done
    iget-object p0, p0, Lcom/android/server/policy/EasyWakeUpManager$1;->this$0:Lcom/android/server/policy/EasyWakeUpManager;
    invoke-static {}, Lcom/android/server/policy/EasyWakeUpXmlParse;->getDriverGesturePath()Ljava/lang/String;
    move-result-object v1
    invoke-virtual {p0, v1, v0}, Lcom/android/server/policy/EasyWakeUpManager;->setGestureValue(Ljava/lang/String;I)V
    return-void
    :cover
    const-string v1, "com.hihonor.android.cover.STATE"
    invoke-virtual {v1, v0}, Ljava/lang/Object;->equals(Ljava/lang/Object;)Z
    move-result v1
    if-eqz v1, :user
    iget-object v0, p0, Lcom/android/server/policy/EasyWakeUpManager$1;->this$0:Lcom/android/server/policy/EasyWakeUpManager;
    const-string v1, "coverOpen"
    const/4 p1, 0x1
    invoke-virtual {p2, v1, p1}, Landroid/content/Intent;->getBooleanExtra(Ljava/lang/String;Z)Z
    move-result p2
    invoke-static {v0, p2}, Lcom/android/server/policy/EasyWakeUpManager;->-$$Nest$fputmIsCoverOpen(Lcom/android/server/policy/EasyWakeUpManager;Z)V
    new-instance p2, Ljava/lang/StringBuilder;
    const-string v0, "COVER_STATE change to "
    invoke-direct {p2, v0}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V
    iget-object v0, p0, Lcom/android/server/policy/EasyWakeUpManager$1;->this$0:Lcom/android/server/policy/EasyWakeUpManager;
    invoke-static {v0}, Lcom/android/server/policy/EasyWakeUpManager;->-$$Nest$fgetmIsCoverOpen(Lcom/android/server/policy/EasyWakeUpManager;)Z
    move-result v0
    invoke-virtual {p2, v0}, Ljava/lang/StringBuilder;->append(Z)Ljava/lang/StringBuilder;
    invoke-virtual {p2}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;
    move-result-object p2
    invoke-static {v2, p2}, Landroid/util/Log;->i(Ljava/lang/String;Ljava/lang/String;)I
    iget-object p1, p0, Lcom/android/server/policy/EasyWakeUpManager$1;->this$0:Lcom/android/server/policy/EasyWakeUpManager;
    invoke-static {p1}, Lcom/android/server/policy/EasyWakeUpManager;->-$$Nest$fgetmIsCoverOpen(Lcom/android/server/policy/EasyWakeUpManager;)Z
    move-result p1
    if-nez p1, :done
    iget-object p0, p0, Lcom/android/server/policy/EasyWakeUpManager$1;->this$0:Lcom/android/server/policy/EasyWakeUpManager;
    invoke-virtual {p0}, Lcom/android/server/policy/EasyWakeUpManager;->turnOffSensorListener()V
    return-void
    :user
    const-string p1, "android.intent.action.USER_SWITCHED"
    invoke-virtual {p1, v0}, Ljava/lang/Object;->equals(Ljava/lang/Object;)Z
    move-result p1
    if-eqz p1, :done
    iget-object p1, p0, Lcom/android/server/policy/EasyWakeUpManager$1;->this$0:Lcom/android/server/policy/EasyWakeUpManager;
    invoke-virtual {p1}, Lcom/android/server/policy/EasyWakeUpManager;->saveTouchPointNodePath()V
    iget-object p0, p0, Lcom/android/server/policy/EasyWakeUpManager$1;->this$0:Lcom/android/server/policy/EasyWakeUpManager;
    invoke-static {p0}, Lcom/android/server/policy/EasyWakeUpManager;->-$$Nest$mupdateEasyWakeSwitchStatus(Lcom/android/server/policy/EasyWakeUpManager;)V
    :done
    return-void
.end method
