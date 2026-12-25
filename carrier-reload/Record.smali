.class public Lcom/android/internal/telephony/HwCarrierConfigCardRecord;
.super Ljava/lang/Object;

.method final marbleInvalidateFiles()V
    .locals 2
    iget v0, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mRecordFlag:I
    # r51 卡型提示分支以 0x7a 识别已加载的 GSM。只给该判定保留加载历史，
    # 多次广播不丢失。真正的策略匹配、文件完成仍只看 mRecordFlag。
    and-int/lit8 v1, v0, 0x40
    if-eqz v1, :reset
    iput v1, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->marbleHintMask:I
:reset
    and-int/lit8 v0, v0, -0x41
    iput v0, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mRecordFlag:I
    # setSpecialFiles 保存的是旧规则传入的列表，不能原地 clear。
    new-instance v0, Ljava/util/ArrayList;
    invoke-direct {v0}, Ljava/util/ArrayList;-><init>()V
    iput-object v0, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mSpecialFiles:Ljava/util/List;
    return-void
.end method
