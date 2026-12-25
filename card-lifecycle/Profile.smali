.class public Lcom/android/internal/telephony/uicc/HwIccRecordsEx;
.super Landroid/os/Handler;

# 每次 getUiccProfileHw 都产生一个新包装，必须比较其底层 UiccProfile 对象。
.method public final marbleProfile()Lcom/android/internal/telephony/uicc/UiccProfile;
    .locals 1
    iget-object v0, p0, Lcom/android/internal/telephony/uicc/HwIccRecordsEx;->mParentApp:Lcom/hihonor/internal/telephony/uicc/UiccCardApplicationEx;
    if-eqz v0, :empty
    invoke-virtual {v0}, Lcom/hihonor/internal/telephony/uicc/UiccCardApplicationEx;->getUiccProfileHw()Lcom/hihonor/internal/telephony/uicc/UiccProfileEx;
    move-result-object v0
    if-eqz v0, :empty
    invoke-virtual {v0}, Lcom/hihonor/internal/telephony/uicc/UiccProfileEx;->getUiccProfile()Lcom/android/internal/telephony/uicc/UiccProfile;
    move-result-object v0
    return-object v0
:empty
    const/4 v0, 0
    return-object v0
.end method
