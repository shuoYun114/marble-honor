.class public Lcom/android/internal/telephony/HwCarrierConfigCardRecord;
.super Ljava/lang/Object;

# 两类卡都能报告 ICCID。等新 SIM 的字段上报或加载结束补报，防止旧值参与新规则匹配。
.method public final marbleResetGsm()V
    .locals 2
    const/4 v0, 0
    iput-object v0, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mGImsi:Ljava/lang/String;
    iput-object v0, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mGMccmnc:Ljava/lang/String;
    iput-object v0, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mIccid:Ljava/lang/String;
    iput-object v0, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mSpn:Ljava/lang/String;
    iput-object v0, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mGid1:Ljava/lang/String;
    iput-object v0, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mGid2:Ljava/lang/String;
    iput v0, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mRecordFlag:I
    new-instance v1, Ljava/util/ArrayList;
    invoke-direct {v1}, Ljava/util/ArrayList;-><init>()V
    iput-object v1, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mSpecialFiles:Ljava/util/List;
    return-void
.end method

# 仅替换同一配置中的 RUIM。保留当前 SIM 已报告的 GSM 字段，重新匹配规则和特殊文件。
.method public final marbleResetCdma()V
    .locals 2
    const/4 v0, 0
    iput-object v0, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mCImsi:Ljava/lang/String;
    iput-object v0, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mCMccmnc:Ljava/lang/String;
    iput-boolean v0, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mIsSingleModeCdmaCard:Z
    iget v1, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mRecordFlag:I
    and-int/lit8 v1, v1, -0x41
    iput v1, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mRecordFlag:I
    new-instance v1, Ljava/util/ArrayList;
    invoke-direct {v1}, Ljava/util/ArrayList;-><init>()V
    iput-object v1, p0, Lcom/android/internal/telephony/HwCarrierConfigCardRecord;->mSpecialFiles:Ljava/util/List;
    return-void
.end method
