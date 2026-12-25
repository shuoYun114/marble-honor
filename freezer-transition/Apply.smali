.class public Lcom/android/server/am/CachedAppOptimizer;
.super Ljava/lang/Object;

# Only this body is transplanted. The AMS handler serializes setting changes.
.method private synthetic lambda$updateUseFreezer$2(Z)V
    .locals 2
    iget-boolean v0, p0, Lcom/android/server/am/CachedAppOptimizer;->mUseFreezer:Z
    if-eq v0, p1, :done
    if-eqz p1, :apply

    iget-object v0, p0, Lcom/android/server/am/CachedAppOptimizer;->mCachedAppOptimizerThread:Lcom/android/server/ServiceThread;
    invoke-virtual {v0}, Lcom/android/server/ServiceThread;->isAlive()Z
    move-result v1
    if-nez v1, :handler
    invoke-virtual {v0}, Lcom/android/server/ServiceThread;->start()V
    :handler
    iget-object v0, p0, Lcom/android/server/am/CachedAppOptimizer;->mFreezeHandler:Landroid/os/Handler;
    if-nez v0, :group
    new-instance v0, Lcom/android/server/am/CachedAppOptimizer$FreezeHandler;
    const/4 v1, 0
    invoke-direct {v0, p0, v1}, Lcom/android/server/am/CachedAppOptimizer$FreezeHandler;-><init>(Lcom/android/server/am/CachedAppOptimizer;Lcom/android/server/am/CachedAppOptimizer-IA;)V
    iput-object v0, p0, Lcom/android/server/am/CachedAppOptimizer;->mFreezeHandler:Landroid/os/Handler;
    :group
    iget-object v0, p0, Lcom/android/server/am/CachedAppOptimizer;->mCachedAppOptimizerThread:Lcom/android/server/ServiceThread;
    invoke-virtual {v0}, Lcom/android/server/ServiceThread;->getThreadId()I
    move-result v0
    const/4 v1, 2
    invoke-static {v0, v1}, Landroid/os/Process;->setThreadGroupAndCpuset(II)V

    # Same monitor as enableFreezer. Keep the setting's pause distinct from dumps.
    :apply
    monitor-enter p0
    :begin
    if-eqz p1, :disable
    iput-boolean p1, p0, Lcom/android/server/am/CachedAppOptimizer;->mUseFreezer:Z
    invoke-virtual {p0, p1}, Lcom/android/server/am/CachedAppOptimizer;->enableFreezer(Z)Z
    const-string v0, "Freezer enabled"
    goto :release
    :disable
    invoke-virtual {p0, p1}, Lcom/android/server/am/CachedAppOptimizer;->enableFreezer(Z)Z
    iput-boolean p1, p0, Lcom/android/server/am/CachedAppOptimizer;->mUseFreezer:Z
    const-string v0, "Freezer disabled"
    :release
    monitor-exit p0
    :end
    .catchall {:begin .. :end} :failed
    const-string v1, "ActivityManager"
    invoke-static {v1, v0}, Landroid/util/Slog;->d(Ljava/lang/String;Ljava/lang/String;)I
    :done
    return-void
    :failed
    move-exception v0
    monitor-exit p0
    throw v0
.end method
