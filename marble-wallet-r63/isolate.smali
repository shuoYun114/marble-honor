.method private static isolateMarbleTsm(Lcom/android/internal/pm/parsing/pkg/ParsedPackage;)V
    .registers 7
    invoke-interface {p0}, Lcom/android/internal/pm/parsing/pkg/ParsedPackage;->getPackageName()Ljava/lang/String;
    move-result-object v0
    const-string v1, "com.miui.tsmclient"
    invoke-virtual {v1, v0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v0
    if-eqz v0, :done
    invoke-interface {p0}, Lcom/android/internal/pm/parsing/pkg/ParsedPackage;->getSharedUserId()Ljava/lang/String;
    move-result-object v0
    const-string v1, "android.uid.nfc"
    invoke-virtual {v1, v0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v0
    if-eqz v0, :done
    invoke-interface {p0}, Lcom/android/internal/pm/parsing/pkg/ParsedPackage;->getBaseApkPath()Ljava/lang/String;
    move-result-object v0
    const-string v1, "@PATH@"
    invoke-virtual {v1, v0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v1
    if-eqz v1, :done
    const v1, 0x10000
    new-array v1, v1, [B
    invoke-static {v0, v1}, Landroid/util/PackageUtils;->computeSha256DigestForLargeFile(Ljava/lang/String;[B)Ljava/lang/String;
    move-result-object v0
    const-string v1, "@SHA256@"
    invoke-virtual {v1, v0}, Ljava/lang/String;->equalsIgnoreCase(Ljava/lang/String;)Z
    move-result v0
    if-eqz v0, :done
    check-cast p0, Lcom/android/internal/pm/parsing/pkg/PackageImpl;
    const/4 v0, 0x0
    invoke-virtual {p0, v0}, Lcom/android/internal/pm/parsing/pkg/PackageImpl;->setSharedUserId(Ljava/lang/String;)Lcom/android/internal/pm/parsing/pkg/PackageImpl;

    # This exact APK requests ACCESS_ESE and lacks the corresponding Android payment permission.
    new-instance v0, Lcom/android/internal/pm/pkg/component/ParsedUsesPermissionImpl;
    const-string v1, "android.permission.NFC_PREFERRED_PAYMENT_INFO"
    const/4 v2, 0x0
    const/4 v3, 0x0
    invoke-static {}, Ljava/util/Collections;->emptySet()Ljava/util/Set;
    move-result-object v4
    move-object v5, v4
    invoke-direct/range {v0 .. v5}, Lcom/android/internal/pm/pkg/component/ParsedUsesPermissionImpl;-><init>(Ljava/lang/String;IILjava/util/Set;Ljava/util/Set;)V
    invoke-virtual {p0, v0}, Lcom/android/internal/pm/parsing/pkg/PackageImpl;->addUsesPermission(Lcom/android/internal/pm/pkg/component/ParsedUsesPermission;)Lcom/android/internal/pm/parsing/pkg/PackageImpl;
    const-string v0, "MarbleHook"
    const-string v1, "Pinned TSM isolated before NFC reconciliation"
    invoke-static {v0, v1}, Landroid/util/Slog;->i(Ljava/lang/String;Ljava/lang/String;)I
    :done
    return-void
.end method
