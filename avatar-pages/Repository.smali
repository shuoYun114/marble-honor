.class public final Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository;
.super Ljava/lang/Object;

# 仅首个请求检查原有 60 秒窗口。设置中只记受理时刻，迟到的成功和失败不再改写它。
.method private static marbleBeginPages(Landroid/content/Context;Z)I
    .locals 10
    const-class v0, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository;
    monitor-enter v0
    :start
    const-string v1, "avatar_init_status_judge"
    const-string v2, "avatar_init_time_control"
    invoke-virtual {p0}, Landroid/content/Context;->getContentResolver()Landroid/content/ContentResolver;
    move-result-object v3
    invoke-static {}, Ljava/lang/System;->currentTimeMillis()J
    move-result-wide v4
    if-eqz p1, :accept
    invoke-static {v1}, Lcom/hihonor/hianalyticsfile/unb;->a(Ljava/lang/String;)Z
    move-result v6
    if-eqz v6, :accept
    const-wide/16 v6, 0
    invoke-static {v3, v2, v6, v7}, Landroid/provider/Settings$System;->getLong(Landroid/content/ContentResolver;Ljava/lang/String;J)J
    move-result-wide v8
    cmp-long v6, v8, v6
    if-eqz v6, :accept
    cmp-long v6, v4, v8
    if-ltz v6, :accept
    sub-long v8, v4, v8
    const-wide/32 v6, 60000
    cmp-long v6, v8, v6
    if-gtz v6, :accept
    const/4 v1, 0
    goto :done
    :accept
    invoke-static {v3, v2, v4, v5}, Landroid/provider/Settings$System;->putLong(Landroid/content/ContentResolver;Ljava/lang/String;J)Z
    move-result v2
    if-eqz v2, :unavailable
    invoke-static {v1, v2}, Lcom/hihonor/hianalyticsfile/unb;->e(Ljava/lang/String;Z)V
    const/4 v1, 1
    goto :done
    :unavailable
    const/4 v1, -1
    :done
    monitor-exit v0
    return v1
    .catch Ljava/lang/RuntimeException; {:start .. :done} :unavailable
    .catchall {:start .. :done} :failed
    :failed
    move-exception v1
    monitor-exit v0
    throw v1
.end method

.method public final g(ILcom/hihonor/hianalyticsfile/s01;ZLjava/lang/String;)V
    .locals 10
    if-eqz p2, :done
    # 两个初始化入口都从第 0 页开始。只有已核对的回调可以续页。
    if-nez p1, :bad_page
    sget-object v0, Lcom/hihonor/hianalyticsfile/q76;->SERVER_CONFIG:Ljava/lang/String;
    invoke-static {}, Lcom/hihonor/hianalyticsfile/q76$a;->a()Lcom/hihonor/hianalyticsfile/q76;
    move-result-object v0
    invoke-virtual {v0}, Lcom/hihonor/hianalyticsfile/q76;->a()Landroid/content/Context;
    move-result-object v6
    invoke-static {v6, p3}, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository;->marbleBeginPages(Landroid/content/Context;Z)I
    move-result v0
    if-gtz v0, :page
    if-eqz v0, :throttled
    const-string v1, "Avatar initialization settings unavailable"
    goto :fail
    :throttled
    const-string v1, "Avatar initialization throttled"
    goto :fail
    :bad_page
    const-string v1, "Invalid avatar page"
    :fail
    const-string v0, "100010"
    invoke-interface {p2, v0, v1}, Lcom/hihonor/hianalyticsfile/s01;->onFail(Ljava/lang/String;Ljava/lang/String;)V
    return-void
    :page
    invoke-static {}, Ljava/lang/System;->currentTimeMillis()J
    move-result-wide v7
    new-instance v0, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;
    move-object v1, p0
    move-object v2, p2
    move v3, p1
    move v4, p3
    move-object v5, p4
    invoke-direct/range {v0 .. v8}, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;-><init>(Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository;Lcom/hihonor/hianalyticsfile/s01;IZLjava/lang/String;Landroid/content/Context;J)V
    const/4 v9, 0
    invoke-virtual {p0, v9, v0, p1, p4}, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository;->h(Ljava/util/List;Lcom/hihonor/hianalyticsfile/gu1;ILjava/lang/String;)V
    :done
    return-void
.end method
