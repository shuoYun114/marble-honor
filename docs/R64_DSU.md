# r64-marble 历史记录

r64 已完成离线发布并在 r65 发布前通过验收。按用户授权，原 9,594,172,062 字节 ZIP 已删除。这里保留轻量验收报告 [verification.json](linux-dsu/r64-marble/Marble_MagicOS11_DSU-r64-marble-trial.verification.json) 和分区摘要 [r64-readback.json](linux-dsu/r64-marble/r64-readback.json)，不再提供已删除的 ZIP 下载链接。

- 历史 SHA-256 为 `19524dd5adb9372b450b4ab2e4fdbc3a9788698c15777115f7181369cfc97ab7`。
- r64 的默认数据卡恢复、冻结、刷新率、钱包、相册和 Hook 逻辑已在 `.r64-evidence/r65/before-retire.log` 中完成离线回归。历史整包报告与摘要可用于记录核对，r64 不再作为当前交付。
- r65 已从固定 data276 五分区基线重新组装，当前包和复验命令见 [R65_DSU.md](R65_DSU.md)。
- 没有操作手机、ADB 或重启。6.6 内核会话依赖的 `r63-repair276` 未删除。
