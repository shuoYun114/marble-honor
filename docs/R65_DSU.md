# Marble MagicOS 11 r65 离线交付

试装包 [Marble_MagicOS11_DSU-r65-marble-trial.zip](linux-dsu/r65-marble/Marble_MagicOS11_DSU-r65-marble-trial.zip)，大小 9,594,176,158 字节。SHA-256 为 `e368242b4495a45ea2e97cf971938c2e2765ed47f84dedd2725e69274865462c`。校验文件在 [SHA-256](linux-dsu/r65-marble/Marble_MagicOS11_DSU-r65-marble-trial.zip.sha256)，分区回读和验收记录分别在 [r65-readback.json](linux-dsu/r65-marble/r65-readback.json) 与 [verification.json](linux-dsu/r65-marble/Marble_MagicOS11_DSU-r65-marble-trial.verification.json)。

## r65 改动

- 版本号推进到 r65。关于手机、设置 APK 和内置 Hook APK 都标记为 r65。Hook 核心代码与 r64 相同，没有因改版本号重写核心。
- 快充状态任务接到插拔事件。开始时以 2、4、6 秒间隔协商，稳定后每 10 秒检查并更新荣耀快充状态。熄屏刷新率任务保持原来的退出行为。300 秒离线模拟中，电池状态读取从 150 次降到 33 次。这个数字只说明脚本做的读取更少，不代表实测耗电或流畅度提升。
- 双卡恢复保留 r64 逻辑。开机和 SIM 状态变化时检查真实槽位与订阅号，仅在用户选择缺失且状态已准备好时恢复。两卡、卡二、用户手动关闭、冲突、加载延迟、服务失败和重试均有本地模拟。
- 保留冻结服务的 Binder.Pged 检查和原有消息路径。保留钱包安全元件授权与通道检查、相册兼容层、Hook 登记和模块作用域控制。
- 关于手机中的荣耀工具入口共 16 项，其中 8 项沿用 r64，新增面对面翻译、镜子、速记、荣耀互联、键鼠共享、屏幕共享、无线投屏和无线显示器。入口组件、导出状态、权限和目标 APK 已离线核对。键鼠共享及互联仍依赖荣耀账号、服务和硬件条件。

## 离线验收

- 五分区包回读、内容摘要和权限等元数据核对通过。system 33,956 条路径，product 191 条，vendor 5,097 条。system_ext 和 odm 与固定基线摘要一致。
- SELinux 检查保留 129,841 项原有冲突，新增冲突为 0。安全元件代码的 307 个 Android 引用均已解析，四组 OMAPI 接口实现检查通过。
- 基础套件 65 项通过，5 项因 r46–r50 历史整镜像不存在而跳过。276 套件 23 项通过。发布、冻结、钱包、图库、Hook、模块和版本套件 62 项通过。r64 的 44 项旧包验收在删除前通过，报告与摘要记录保留。
- 双卡测试、充电 USB/AC、失败广播退避、拔线清除、重新接线和 300 秒轮询都使用本地脚本模拟。没有调用 ADB。
- 5.10.276 宿主内核、模块版本、SurfaceFlinger 与 QTI composer 标记通过离线检查。r65 版本识别和 ZIP SHA-256 在删除旧包后重新复验通过。

完整日志保存在 `.r64-evidence/r65/`。检查命令如下。

```bash
run=.r63-evidence/kernel66/dsu/run.sh
bash "$run" python3 -Bu build_marble_r65.py --verify
bash "$run" python3 -B inspect_marble_version.py --image linux-dsu/r65-marble/Marble_MagicOS11_DSU-r65-marble-trial.zip
bash "$run" python3 -B inspect_marble_version.py
bash "$run" python3 -B check_marble_276.py --image linux-dsu/r65-marble
cd linux-dsu/r65-marble
sha256sum -c Marble_MagicOS11_DSU-r65-marble-trial.zip.sha256
```

## 实机缺口

没有连接或操作手机，没有重启或切换 DSU。新数据环境的双卡自动恢复、实际联网、钱包登录和云同步、相册编辑保存与返回、Hook 实际加载、荣耀工具的可见性和硬件功能都未实测。第二屏卡住和互传仍缺新证据。刷新率和耗电没有实机对比，所以不能承诺这些问题已彻底解决。

设置与 Hook APK 由本机构建密钥签名，不能保证覆盖已有安装。试装应使用新的 DSU 数据环境，不要为此清理原有数据。

用户授权下已删除 r64 的 9,594,172,062 字节 ZIP 和它的 SHA 校验旁文件，保留轻量分区报告与验收报告。r63-repair276 仍保留，因为 6.6 内核会话的只读脚本直接引用它。没有修改手机、6.6 内核工作树或会话文件。
