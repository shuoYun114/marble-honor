.class public Lcom/android/internal/telephony/HwCarrierConfigCardManager;
.super Ljava/lang/Object;

# 同一配置的多个应用可同时存活。仅跨配置的旧对象长期失效，同配置冲突只在新对象登记期间生效。
.method public final marbleAllowsRecord(ILcom/android/internal/telephony/uicc/HwIccRecordsEx;)Z
    .locals 2
    if-eqz p2, :no
    if-ltz p1, :no
    iget-boolean v0, p2, Lcom/android/internal/telephony/uicc/HwIccRecordsEx;->marbleRetired:Z
    if-nez v0, :no
    instance-of v0, p2, Lcom/android/internal/telephony/uicc/HwRuimRecords;
    if-nez v0, :ruim
    sget-object v0, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mSimRecords:[Lcom/android/internal/telephony/uicc/HwSIMRecords;
    goto :check
:ruim
    sget-object v0, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mRuimRecords:[Lcom/android/internal/telephony/uicc/HwRuimRecords;
:check
    if-eqz v0, :no
    array-length v1, v0
    if-ge p1, v1, :no
    aget-object v0, v0, p1
    if-eqz v0, :allow
    if-ne v0, p2, :no
:allow
    const/4 v0, 1
    return v0
:no
    const/4 v0, 0
    return v0
.end method

.method private marbleClearPolicy(I)V
    .locals 2
    const/4 v1, 0
    sget-object v0, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mCarrierPolicyRule:[Lhihonor/cust/aidl/SimMatchRule;
    aput-object v1, v0, p1
    sget-object v0, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mCarrierPolicyUpdated:[Z
    aput-boolean v1, v0, p1
    sget-object v0, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mSpecialFileCount:[I
    aput v1, v0, p1
    sget-object v0, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mSpecialFileRequestState:[I
    aput v1, v0, p1
    return-void
.end method

# 仅在登记 SIM 或 RUIM 时调用，原有槽位校验已经通过。v0 同类旧对象，v1 另一种卡应用。
.method private marblePrepareRecord(ILcom/android/internal/telephony/uicc/HwIccRecordsEx;)V
    .locals 6
    const/4 v4, 0
    const/4 v5, 1
    iput-boolean v4, p2, Lcom/android/internal/telephony/uicc/HwIccRecordsEx;->marbleRetired:Z
    sget-object v0, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mSimRecords:[Lcom/android/internal/telephony/uicc/HwSIMRecords;
    aget-object v0, v0, p1
    sget-object v1, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mRuimRecords:[Lcom/android/internal/telephony/uicc/HwRuimRecords;
    aget-object v1, v1, p1
    instance-of v2, p2, Lcom/android/internal/telephony/uicc/HwRuimRecords;
    if-eqz v2, :ordered
    move-object v3, v0
    move-object v0, v1
    move-object v1, v3
:ordered
    if-eq v0, p2, :done
    if-eqz v1, :single
    invoke-virtual {p2}, Lcom/android/internal/telephony/uicc/HwIccRecordsEx;->marbleProfile()Lcom/android/internal/telephony/uicc/UiccProfile;
    move-result-object v3
    if-eqz v3, :same
    invoke-virtual {v1}, Lcom/android/internal/telephony/uicc/HwIccRecordsEx;->marbleProfile()Lcom/android/internal/telephony/uicc/UiccProfile;
    move-result-object v4
    if-eqz v4, :same
    if-eq v3, v4, :same
    # 配置不同。把原 SIM (无 SIM 时传 null) 交给厂商完整清理，保留 eUICC/MEP 更新。
    sget-object v3, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mSimRecords:[Lcom/android/internal/telephony/uicc/HwSIMRecords;
    aget-object v3, v3, p1
    invoke-virtual {p0, p1, v3}, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->destory(ILcom/android/internal/telephony/uicc/HwIccRecordsEx;)V
    const/4 v4, 0
    sget-object v3, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mRuimRecords:[Lcom/android/internal/telephony/uicc/HwRuimRecords;
    aput-object v4, v3, p1
    iput-boolean v5, v1, Lcom/android/internal/telephony/uicc/HwIccRecordsEx;->marbleRetired:Z
    if-eqz v0, :done
    iput-boolean v5, v0, Lcom/android/internal/telephony/uicc/HwIccRecordsEx;->marbleRetired:Z
    return-void
:single
    if-eqz v0, :done
    invoke-virtual {p0, p1, v0}, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->destory(ILcom/android/internal/telephony/uicc/HwIccRecordsEx;)V
    invoke-virtual {p2}, Lcom/android/internal/telephony/uicc/HwIccRecordsEx;->marbleProfile()Lcom/android/internal/telephony/uicc/UiccProfile;
    move-result-object v3
    if-eqz v3, :done
    invoke-virtual {v0}, Lcom/android/internal/telephony/uicc/HwIccRecordsEx;->marbleProfile()Lcom/android/internal/telephony/uicc/UiccProfile;
    move-result-object v4
    if-eqz v4, :done
    if-eq v3, v4, :done
    iput-boolean v5, v0, Lcom/android/internal/telephony/uicc/HwIccRecordsEx;->marbleRetired:Z
    return-void
:same
    # 同一配置或无法判断时保留另一应用，清理被替换一侧的缓存。
    if-eqz v0, :done
    invoke-direct {p0, p1}, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->marbleClearPolicy(I)V
    sget-object v3, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mCardRecords:[Lcom/android/internal/telephony/HwCarrierConfigCardRecord;
    aget-object v3, v3, p1
    if-nez v2, :replace_ruim
    invoke-virtual {v3}, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->marbleResetGsm()V
    return-void
:replace_ruim
    invoke-virtual {v3}, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->marbleResetCdma()V
:done
    return-void
.end method

# 迟到的异步事件不能用于恢复登记，必须仍有同一个受理对象。
.method public final marbleCurrentSim(ILcom/android/internal/telephony/uicc/HwSIMRecords;)Z
    .locals 2
    invoke-virtual {p0, p1, p2}, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->marbleAllowsRecord(ILcom/android/internal/telephony/uicc/HwIccRecordsEx;)Z
    move-result v0
    if-eqz v0, :no
    sget-object v1, Lcom/android/internal/telephony/HwCarrierConfigCardManager;->mSimRecords:[Lcom/android/internal/telephony/uicc/HwSIMRecords;
    aget-object v1, v1, p1
    if-eq v1, p2, :done
:no
    const/4 v0, 0
:done
    return v0
.end method
