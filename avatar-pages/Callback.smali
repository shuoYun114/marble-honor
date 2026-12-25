.class public final Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;
.super Ljava/lang/Object;

# 每个分页回调只允许一个终态。持锁期间不触发下游回调或网络操作。
.field private marbleConsumed:Z
# 每个续页请求在发送前记录首页的总页数。并发初始化不共享此字段。
.field private marbleExpectedPages:I

.method private marbleClaimPage()Z
    .locals 1
    monitor-enter p0
    :start
    iget-boolean v0, p0, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;->marbleConsumed:Z
    if-nez v0, :duplicate
    const/4 v0, 1
    iput-boolean v0, p0, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;->marbleConsumed:Z
    goto :done
    :duplicate
    const/4 v0, 0
    :done
    monitor-exit p0
    :end
    return v0
    .catchall {:start .. :end} :failed
    :failed
    move-exception v0
    monitor-exit p0
    throw v0
.end method

.method public final onFail(Ljava/lang/String;Ljava/lang/String;)V
    .locals 1
    invoke-direct {p0}, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;->marbleClaimPage()Z
    move-result v0
    if-eqz v0, :done
    iget-object v0, p0, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;->val$callback:Lcom/hihonor/hianalyticsfile/s01;
    if-eqz v0, :done
    invoke-interface {v0, p1, p2}, Lcom/hihonor/hianalyticsfile/s01;->onFail(Ljava/lang/String;Ljava/lang/String;)V
    :done
    return-void
.end method

.method public onSuccess(Lcom/hihonor/magicvoice/yoyoavatar/bean/response/AvatarResources;)V
    .locals 10
    invoke-direct {p0}, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;->marbleClaimPage()Z
    move-result v0
    if-eqz v0, :done
    iget-object v0, p0, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;->val$callback:Lcom/hihonor/hianalyticsfile/s01;
    if-eqz v0, :done
    if-eqz p1, :invalid
    invoke-virtual {p1}, Lcom/hihonor/magicvoice/yoyoavatar/bean/response/AvatarResources;->d()Ljava/util/List;
    move-result-object v1
    if-eqz v1, :invalid
    iget v1, p0, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;->val$avatarPageNum:I
    if-ltz v1, :invalid
    invoke-virtual {p1}, Lcom/hihonor/hianalyticsfile/m31;->a()I
    move-result v2
    if-ne v1, v2, :invalid
    invoke-virtual {p1}, Lcom/hihonor/hianalyticsfile/m31;->b()I
    move-result v2
    if-ge v1, v2, :invalid
    # 不能把截断的列表当成完整数据传给数据库初始化。
    const/4 v3, 5
    if-gt v2, v3, :limit
    if-eqz v1, :count_ok
    iget v3, p0, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;->marbleExpectedPages:I
    if-ne v2, v3, :invalid
    :count_ok
    add-int/lit8 v3, v1, 1
    if-eq v3, v2, :last
    const/4 v4, 0
    invoke-interface {v0, p1, v1, v4}, Lcom/hihonor/hianalyticsfile/s01;->a(Lcom/hihonor/magicvoice/yoyoavatar/bean/response/AvatarResources;IZ)V

    # 续页沿用本次初始化的回调、来源和上下文，直接走原 h() 传输路径。
    move v9, v2
    move-object v2, v0
    new-instance v0, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;
    iget-object v1, p0, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;->this$0:Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository;
    iget-boolean v4, p0, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;->val$isNeedControl:Z
    iget-object v5, p0, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;->val$reqSource:Ljava/lang/String;
    iget-object v6, p0, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;->val$mContext:Landroid/content/Context;
    iget-wide v7, p0, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;->val$currentTime:J
    invoke-direct/range {v0 .. v8}, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;-><init>(Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository;Lcom/hihonor/hianalyticsfile/s01;IZLjava/lang/String;Landroid/content/Context;J)V
    iput v9, v0, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository$a;->marbleExpectedPages:I
    const/4 v9, 0
    invoke-virtual {v1, v9, v0, v3, v5}, Lcom/hihonor/magicvoice/yoyoavatar/repository/AvatarRemoteRepository;->h(Ljava/util/List;Lcom/hihonor/hianalyticsfile/gu1;ILjava/lang/String;)V
    goto :done
    :last
    const/4 v2, 1
    invoke-interface {v0, p1, v1, v2}, Lcom/hihonor/hianalyticsfile/s01;->a(Lcom/hihonor/magicvoice/yoyoavatar/bean/response/AvatarResources;IZ)V
    goto :done
    :limit
    const-string v2, "Avatar page limit exceeded"
    goto :fail
    :invalid
    const-string v2, "Invalid avatar page"
    :fail
    const-string v1, "100010"
    invoke-interface {v0, v1, v2}, Lcom/hihonor/hianalyticsfile/s01;->onFail(Ljava/lang/String;Ljava/lang/String;)V
    :done
    return-void
.end method
