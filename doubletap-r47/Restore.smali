.class public Lcom/android/server/policy/EasyWakeUpManager;
.super Ljava/lang/Object;

.method public saveTouchPointNodePath()V
    .locals 7
    iget-object v0, p0, Lcom/android/server/policy/EasyWakeUpManager;->mContext:Landroid/content/Context;
    invoke-virtual {v0}, Landroid/content/Context;->getContentResolver()Landroid/content/ContentResolver;
    move-result-object v0
    const/4 v3, -0x2
    const-string/jumbo v1, "persist.sys.surpport.easyflag"
    invoke-static {}, Lcom/android/server/policy/EasyWakeUpXmlParse;->getDefaultSupportValueFromCust()I
    move-result v2
    invoke-static {v0, v1, v2, v3}, Landroid/provider/Settings$Secure;->putIntForUser(Landroid/content/ContentResolver;Ljava/lang/String;II)Z
    const-string v1, "com.hihonor.easywakeup.position"
    invoke-static {}, Lcom/android/server/policy/EasyWakeUpXmlParse;->getDriverPostionPath()Ljava/lang/String;
    move-result-object v2
    invoke-static {v0, v1, v2, v3}, Landroid/provider/Settings$Secure;->putStringForUser(Landroid/content/ContentResolver;Ljava/lang/String;Ljava/lang/String;I)Z
    const-string v1, "com.hihonor.easywakeup.gesture"
    invoke-static {}, Lcom/android/server/policy/EasyWakeUpXmlParse;->getDriverGesturePath()Ljava/lang/String;
    move-result-object v4
    invoke-static {v0, v1, v4, v3}, Landroid/provider/Settings$Secure;->putStringForUser(Landroid/content/ContentResolver;Ljava/lang/String;Ljava/lang/String;I)Z
    invoke-direct {p0}, Lcom/android/server/policy/EasyWakeUpManager;->saveParsedItemsToDb()V

    const-string/jumbo v1, "wakeup_double_switch_state"
    const/4 v2, -0x1
    invoke-static {v0, v1, v2, v3}, Landroid/provider/Settings$Secure;->getIntForUser(Landroid/content/ContentResolver;Ljava/lang/String;II)I
    move-result v5
    if-ltz v5, :fallback
    const/4 v6, 0x1
    if-le v5, v6, :apply
    :fallback
    # 旧标志和 setDoubleTouchState 固定写主用户，其他用户不能继承它。
    invoke-static {}, Landroid/app/ActivityManager;->getCurrentUser()I
    move-result v1
    const/4 v5, 0x0
    if-nez v1, :apply
    invoke-direct {p0}, Lcom/android/server/policy/EasyWakeUpManager;->getFlagValue()I
    move-result v1
    invoke-direct {p0, v1, v2}, Lcom/android/server/policy/EasyWakeUpManager;->shouldResetTouchValue(II)Z
    move-result v6
    if-eqz v6, :legacy
    invoke-static {}, Lcom/android/server/policy/EasyWakeUpXmlParse;->getDefaultValueFromCust()I
    move-result v1
    invoke-direct {p0, v1}, Lcom/android/server/policy/EasyWakeUpManager;->setFlagValue(I)V
    invoke-direct {p0}, Lcom/android/server/policy/EasyWakeUpManager;->saveParsedItemsToDb()V
    :legacy
    invoke-direct {p0, v1}, Lcom/android/server/policy/EasyWakeUpManager;->setCemwValuesForDriver(I)I
    move-result v5
    if-eqz v6, :apply
    invoke-direct {p0, v5}, Lcom/android/server/policy/EasyWakeUpManager;->setDoubleTouchState(I)V
    :apply
    invoke-virtual {p0, v4, v5}, Lcom/android/server/policy/EasyWakeUpManager;->setGestureValue(Ljava/lang/String;I)V
    invoke-direct {p0}, Lcom/android/server/policy/EasyWakeUpManager;->readDatabaseItems()V
    return-void
.end method
