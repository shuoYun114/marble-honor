.class public Lcom/android/internal/telephony/uicc/HwSIMRecords;
.super Lcom/android/internal/telephony/uicc/HwIccRecordsEx;

# 外层 Message 和 Bundle 留在电话进程，OEM 下层把原 Message 放在 userObj，返回时只改 obj。
# 每次 loadSpecialPathFile 都新建 Bundle，用对象身份区分相同路径和编号的不同请求。
.method public final marbleStartBatch()V
    .locals 1
    new-instance v0, Ljava/util/concurrent/ConcurrentHashMap;
    invoke-direct {v0}, Ljava/util/concurrent/ConcurrentHashMap;-><init>()V
    iput-object v0, p0, Lcom/android/internal/telephony/uicc/HwSIMRecords;->marblePending:Ljava/util/concurrent/ConcurrentHashMap;
    return-void
.end method

.method private marbleEnqueue(Landroid/os/Bundle;)V
    .locals 1
    iget-object v0, p0, Lcom/android/internal/telephony/uicc/HwSIMRecords;->marblePending:Ljava/util/concurrent/ConcurrentHashMap;
    if-eqz v0, :end
    invoke-virtual {v0, p1, p1}, Ljava/util/concurrent/ConcurrentHashMap;->put(Ljava/lang/Object;Ljava/lang/Object;)Ljava/lang/Object;
:end
    return-void
.end method

.method public final marbleConsume(Landroid/os/Message;)Z
    .locals 2
    iget-object v0, p0, Lcom/android/internal/telephony/uicc/HwSIMRecords;->marblePending:Ljava/util/concurrent/ConcurrentHashMap;
    if-eqz v0, :no
    invoke-virtual {p1}, Landroid/os/Message;->peekData()Landroid/os/Bundle;
    move-result-object v1
    if-eqz v1, :no
    invoke-virtual {v0, v1}, Ljava/util/concurrent/ConcurrentHashMap;->remove(Ljava/lang/Object;)Ljava/lang/Object;
    move-result-object v1
    if-eqz v1, :no
    iget-object v1, p0, Lcom/android/internal/telephony/uicc/HwSIMRecords;->marblePending:Ljava/util/concurrent/ConcurrentHashMap;
    if-ne v0, v1, :no
    const/4 v0, 1
    return v0
:no
    const/4 v0, 0
    return v0
.end method
