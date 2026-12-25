# Marble MagicOS 11 r66 离线交付

试装包 [Marble_MagicOS11_DSU-r66-marble-trial.zip](linux-dsu/r66-marble/Marble_MagicOS11_DSU-r66-marble-trial.zip)，大小 9,594,221,214 字节。SHA-256 为 `07154db4304c94fd7adb3ee1633d8dd665d1b768bebc0d269a28f68d94e94c9b`。校验文件在 [SHA-256](linux-dsu/r66-marble/Marble_MagicOS11_DSU-r66-marble-trial.zip.sha256)，分区回读和验收记录分别在 [r66-readback.json](linux-dsu/r66-marble/r66-readback.json) 与 [verification.json](linux-dsu/r66-marble/Marble_MagicOS11_DSU-r66-marble-trial.verification.json)。

## r66 改动（基于 r65 真机实测修复 + 通用第三方 Xposed 加载）

- **修复 r64/r65 全机锁死 60Hz 退化**：r65 真机实测确认荣耀 SurfaceFlinger 不会消费 AOSP `DisplayModeDirector` 策略，导致全机一直卡在 60Hz。r66 在 `marble_refresh_sync.sh` 中恢复 `service call SurfaceFlinger 1035 i32 "$MODE"`（60Hz→0、90Hz→2、120Hz→1、智能 60–120Hz→1，并严格校验 `Result: Parcel(NULL)` 与当前用户），同时完整保留 r64/r65 的熄屏自动退出、亮屏/切档/SurfaceFlinger 重启事件拉起，以及 10 秒快充轮询与拔线退出。
- **修复双击电源键快捷刷卡被手电筒抢占**：r65 真机日志实锤 `persist.sys.shortcut.power_double_click=3`（手电筒）会直接截走双击电源键。r66 在 `wallet-compat.apk`（`PowerShortcutCompat.java`，完整保留 `repair276` 的 `com.android.se` 跨用户广播修复）中补入 `PhoneWindowManager.getMaxMultiPressPowerCount()` 与 `powerPress()` 接管：当用户在设置中开启 `syhx_tsm_power_shortcut=1` 且 `MITSMClient.apk` 校验通过时，无论系统快捷方式是手电筒还是关闭，亮屏/熄屏双击电源键均优先拉起小米卡包换卡页（不解除锁屏、1 秒防抖、不影响单击/三击/长按）；关闭开关则完全恢复荣耀原生快捷方式。
- **补齐通用第三方 Xposed 模块加载**：
  - `system_server` 内置模块在启动完成、配置变更及应用安装/更新/卸载时，校验已启用第三方模块并原子同步至 `/data/system/marblehook/scopes.json`。
  - `libmarblehook.so` 在 zygote / USAP 进程特化（drop 权限）前读取 `scopes.json`，仅对命中作用域的进程激活 LSPlant 并传入匹配模块清单（零 SELinux 新增规则，零未命中应用开销，禁止第三方模块使用 `"*"` 通配符，保留独立 LSPosed 框架避让和紧急熔断开关）。
  - `marblehook-core.dex` 补齐 `parseUserModules`、多 APK/原生库 `PathClassLoader`、异常隔离以及常用 Xposed API 82/93 扩展（`XposedBridge.getXposedVersion`、`MethodHookParam.getObjectExtra/setObjectExtra`、`XposedHelpers` 附加字段与重载、`XSharedPreferences` 兼容层）。
  - `MarbleHookSettings.apk` 升级至 `r66`，支持任意已安装第三方 Xposed 模块的总开关与可搜索应用多选作用域（含可选系统框架 `android`），即时写入并回读 `Settings.Global`（`marble_hook_user_modules`）。
- **保留 r65 已通过真机与离线验证的基线能力**：双卡/卡二默认数据卡自动恢复（r65 全新启动实机已验证通过）、墓碑冻结 `Binder.Pged` 检查（r65 实机已验证生效）、小米原厂安全元件与 0 崩溃修复、相册双进程编辑兼容、16 项荣耀工具设置入口（`MarblePortAboutR66.apk`）。
- **工具链改进**：`check_marble_276.py --adb` 兼容非 root shell 读取部分 vendor 只读文件受限的场景，严格核对所有可读项并明确列出跳过的受限路径，不削弱离线校验。

## 离线验收

- 五分区包回读、内容摘要与元数据核对通过：`system` 33,956 条、`product` 191 条、`vendor` 5,097 条路径；`system_ext` 与 `odm` 与 `data276` 固定基线一致。
- SELinux 保留 129,841 项原有冲突，**新增冲突为 0**；安全元件 307 项 Android 引用全部解析，四组 OMAPI 接口 27 项实现齐全。
- `test_marble_r66` 9 项全过（覆盖原生 C++ 作用域解析与通配符拦截、LSPosed 避让、通用第三方模块调度与崩溃隔离、双击电源键覆盖手电筒与关闭回退、四档 1035 切档与熄屏退出、整包版本识别与混装拦截）。
- 基础套件 65 项通过（5 项缺 `r46`–`r50` 历史镜像按规则跳过），双卡与 276 套件 14 项通过，钱包与相册回调回放 12 项通过，冻结回放 39 项通过，5.10.276 宿主核对与独立 SHA-256 校验通过。

完整日志保存在 `.r64-evidence/r66/`。复验命令如下：

```bash
run=.r63-evidence/kernel66/dsu/run.sh
bash "$run" python3 -Bu build_marble_r66.py --verify
bash "$run" python3 -B inspect_marble_version.py
bash "$run" python3 -B check_marble_276.py --image linux-dsu/r66-marble
bash "$run" python3 -B -m unittest -v test_marble_r66
(cd linux-dsu/r66-marble && sha256sum -c Marble_MagicOS11_DSU-r66-marble-trial.zip.sha256)
```

## 实机待验项

尚未在手机上安装启动 `r66-marble`：
1. 亮屏 120Hz / 90Hz / 60Hz / 智能档真实切换与流畅度（确认底层 SurfaceFlinger 离开 60Hz），以及熄屏待机耗电。
2. 开启 `syhx_tsm_power_shortcut` 后，亮屏与熄屏双击电源键直达小米卡包且不再触发手电筒；关闭后恢复原生手电筒。
3. 安装任意第三方 Xposed 模块，在 `MarbleHook 设置` 中开启并勾选作用域，重启目标应用验证实际加载生效。
4. 钱包卡片云同步、相册编辑另存返回、16 项荣耀工具硬件联动、第二屏卡住与荣耀互传现场取证。

设置与 Hook APK 使用本机开发密钥签名，试装请在**全新 DSU 数据环境**进行，不要清理用户原有数据。旧版 `r65` ZIP 与 `.sha256` 在 `r66` 全套离线验收通过后按用户授权清理，保留 `r65` 轻量报告与 `r63-repair276`（6.6 内核会话依赖）。
