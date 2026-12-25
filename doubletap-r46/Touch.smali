.class public Lcom/android/server/policy/EasyWakeUpManager;
.super Ljava/lang/Object;

# 只替换原有下发方法。手势权限、设置持久化和自动关闭由荣耀原有调用方管理。
.method public setGestureValue(Ljava/lang/String;I)V
    .locals 8
    if-ltz p2, :done
    const-string v6, "EasyWakeUpManager"
    const-string v7, "vendor.xiaomi.hw.touchfeature\u00401.0::ITouchFeature"
    const/4 v5, 0x0
    :lookup
    const-string v0, "default"
    invoke-static {v7, v0, v5}, Landroid/os/HwBinder;->getService(Ljava/lang/String;Ljava/lang/String;Z)Landroid/os/IHwBinder;
    move-result-object v0
    :lookup_end
    .catch Ljava/lang/Exception; {:lookup .. :lookup_end} :unavailable
    if-eqz v0, :missing

    new-instance v2, Landroid/os/HwParcel;
    invoke-direct {v2}, Landroid/os/HwParcel;-><init>()V
    new-instance v3, Landroid/os/HwParcel;
    invoke-direct {v3}, Landroid/os/HwParcel;-><init>()V
    :send
    invoke-virtual {v2, v7}, Landroid/os/HwParcel;->writeInterfaceToken(Ljava/lang/String;)V
    # 主屏 0，Goodix 双击模式 14，Double_Touch 只取开关第 0 位。
    invoke-virtual {v2, v5}, Landroid/os/HwParcel;->writeInt32(I)V
    const/16 v4, 0xe
    invoke-virtual {v2, v4}, Landroid/os/HwParcel;->writeInt32(I)V
    and-int/lit8 v4, p2, 0x1
    invoke-virtual {v2, v4}, Landroid/os/HwParcel;->writeInt32(I)V
    const/4 v1, 0x1
    invoke-interface {v0, v1, v2, v3, v5}, Landroid/os/IHwBinder;->transact(ILandroid/os/HwParcel;Landroid/os/HwParcel;I)V
    invoke-virtual {v3}, Landroid/os/HwParcel;->verifySuccess()V
    invoke-virtual {v3}, Landroid/os/HwParcel;->readInt32()I
    move-result v0
    :send_end
    .catch Ljava/lang/Exception; {:send .. :send_end} :failed
    if-eqz v0, :release
    const-string v0, "TouchFeature rejected double tap"
    invoke-static {v6, v0}, Landroid/util/Slog;->w(Ljava/lang/String;Ljava/lang/String;)I
    goto :release
    :failed
    move-exception v0
    const-string v1, "TouchFeature double tap failed"
    invoke-static {v6, v1, v0}, Landroid/util/Slog;->w(Ljava/lang/String;Ljava/lang/String;Ljava/lang/Throwable;)I
    :release
    invoke-virtual {v2}, Landroid/os/HwParcel;->releaseTemporaryStorage()V
    invoke-virtual {v2}, Landroid/os/HwParcel;->release()V
    invoke-virtual {v3}, Landroid/os/HwParcel;->release()V
    return-void

    :unavailable
    move-exception v0
    :missing
    const-string v0, "TouchFeature unavailable for double tap"
    invoke-static {v6, v0}, Landroid/util/Slog;->w(Ljava/lang/String;Ljava/lang/String;)I
    :done
    return-void
.end method
