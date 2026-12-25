.class public Lcom/android/internal/telephony/HwCarrierConfigCardManager;
.super Ljava/lang/Object;

# 仅由 UPDATE_CARRIER_INFO 的 0..MAX_PHONE_COUNT-1 循环调用。原循环负责清策略并重查。
.method final marbleInvalidateBatch(I)V
    .locals 2
    const/4 v1, 0
    sget-object v0, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mSpecialFileRequestState:[I
    aput v1, v0, p1
    sget-object v0, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mSpecialFileCount:[I
    aput v1, v0, p1

    # 即使本次查询返回 null、不需文件或必填字段未齐，旧 Bundle 也必须失效。
    sget-object v0, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mSimRecords:[Lcom/android/internal/telephony/uicc/HwSIMRecords;
    if-eqz v0, :card
    aget-object v0, v0, p1
    if-eqz v0, :card
    invoke-virtual {v0}, Lcom/android/internal/telephony/uicc/HwSIMRecords;->marbleStartBatch()V
:card
    sget-object v0, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mCardRecords:[Lcom/android/internal/telephony/HwCarrierConfigCardRecord;
    aget-object v0, v0, p1
    if-eqz v0, :end
    invoke-virtual {v0}, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->marbleInvalidateFiles()V
:end
    return-void
.end method
