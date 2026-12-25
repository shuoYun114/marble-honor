# marble r63 小米卡包离线集成

在仓库根目录执行

```sh
bash marble-wallet-r63/build.sh
python3 -Bu -m unittest -v test_marble_r63_wallet
```

构建使用本机 javac、d8、aapt2、zipalign、apksigner，默认读取 android-34/android.jar 编译公开接口。系统私有接口按 r59 的 API 37 实测签名绑定。源码树 /mnt/d/system/MiCardCompatFresh 只读，沿用 wallet-all-in-one 的本地构建证书，不复制密钥。Xposed API 82 仅参与编译。第二个 DEX 为原适配脚本转换两处 HexEncoding 引用的 MIUI 框架，第三个为原 MiCloud SDK 的 classes.dex。两者均与原合并 Hook 内的对应 DEX 摘要一致。

## 构建接入

在 r46_erofs.extract 之后、write_tar 之前，对相应分区调用 marble_wallet_r63.apply_system(tree, nodes) 和 apply_system_ext(tree, nodes)。每个方法返回新增相对路径列表。plan() 返回 manifest.json 同结构的数据。各路径相对镜像根目录，system.img 含 system/ 前缀。遇到已有目标文件会拒绝覆盖。六个小米 APK 在集成时从原目录读取并校验，保持 Xiaomi 原签名。按原始 extractNativeLibs 声明提取 86 个 ARM64 库。账号的库直接从 APK 加载。system_ext 两个 APK 均声明 library，miui-libraries.xml 按相同名称和实际路径注册。

以现有目录为模板创建目录和文件，root:root，0755/0644，u:object_r:system_file:s0。未引入新 SELinux 域、服务、类型转换或策略授权。r61 静态检查引擎读取 system、system_ext、product、vendor 的策略，odm 无独立 CIL。未执行平台策略编译或开机测试。

## 加载条件

- r63 的 services.jar 已在首次扫描前静态隔离固定版本 TSM。独立 UID 不能证明 MarbleHook 已启动。
- FrameworkEntry 仅对小米账号加载兼容类。IsolationEntry 在 API 37 的 InstallPackageHelper.prepareInitialScanRequest 前核对包名、android.uid.nfc 和固定 APK SHA-256。只清除匹配对象的 sharedUserId。保留系统签名校验。独立 UID 由包管理器分配。
- system/framework/marblehook 中的 APK 用于加载。system/app/WalletCompat 的同字节副本负责让系统注册 ConsentActivity。声明页核对调用包和摘要，用户自行选择。
- 手机端双击需进入原生钱包分支。PhoneWindowManager.powerPress(JIIZ)V 记录计数，仅在同步调用 HwPhoneWindowManagerEx.launchWalletSwipe(Landroid/os/Handler;J)V 时处理双击。沿用 syhx_tsm_power_shortcut，未设置时仅在默认钱包为 com.mipay.wallet 或 com.miui.tsmclient 时接管。校验 TSM 后以当前用户启动 DoubleClickActivity，不解除锁屏。
- framework.jar 未发现 IdProviderImpl.getVAID。运行时仍先探测，接口缺失且原结果为空时通过 TelephonyManager.getImei(0) 获取系统允许读取的值。拒绝时保持原结果，不输出标识值。
- TSM 原 getSeRouting 返回 -1 时才查询系统首选支付服务的路由。只有明确返回 eSE 或 eSE1 才映射为 1。NFC_PREFERRED_PAYMENT_INFO 是普通权限，仅对已固定、声明小米 ACCESS_ESE 的 TSM 追加请求。它不授予安全元件通道访问权。
- SmartcardService 的 HwCustTerminalImpl 对特定钱包检查 com.hihonor.permission.SE_ACCESS，另有包名与证书列表。SECURE_ELEMENT_PRIVILEGED_OPERATION 用于 Terminal.reset。未授予重置权限、未修改服务或 ARA。odm/etc/permissions/sku_marble/android.hardware.se.omapi.ese.xml 是特性声明。vendor/etc 和 odm/etc/nfc 未发现 ESE_WHITELIST_APP。无法离线确认小米 TSM 能打开管理通道。
- vendor 已有 bin/mtd@1.3、bin/mlipayd@1.1、lib64/libmt@1.3.so、lib64/libmlipay@1.1.so、对应 init 和 VINTF 文件。镜像中的 mlipay 文件与源模块摘要不同，保留镜像原配对。测试检查两组服务和实现库直接依赖导出的 Xiaomi 符号，不代替运行时链接或服务注册测试。

交付范围为解包树集成模块、已签名 Hook 和测试。未生成或写入分区镜像，未操作设备。开机扫描时序、实际 UID、账号登录、锁屏启动、真实路由、读卡和支付均未经真机验证。


## 实机快照后的调整

- com.android.se 只报告 SecureElementService.onCreate 是否返回成功，不改变通道访问规则。账号进程通过系统签名比较后，只对可见性尚未定义的小米账号调用公开的 AccountManager 接口。
- TSM 的两项 MIUI 偏好 persist.nfc_cfg.selectcard 和 persist.nfc_cfg.filterenable 在写入被拒时仅缓存在当前进程。不会改写系统路由。
- 六个原包均未声明 Android 支付卡模拟服务。删除荣耀钱包后，小米钱包仍缺少可供系统注册的支付组件。检测到 eSE 硬件不能证明已选择该钱包。详见 [离线核验报告](../R63_LIVE_FIXES.md)。
