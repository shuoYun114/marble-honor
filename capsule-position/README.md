# marble 竖屏状态栏与流体云

在项目根目录运行 `python3 -B -m unittest -v test_marble_capsule`。脚本用 r59-connect 发布校验表核对 `linux-dsu/r59-connect/` 中五个镜像的大小和 SHA-256，用 `dump.erofs` 只读提取 system 和 product 中的资源，再用本地 `aapt2` 编译和回读。测试还调用项目原有的签名校验工具。

## 接入 product 构建

在现有构建流程中使用独立的空目录 `directory`（`pathlib.Path`）和项目现有签名参数。入口只生成自己的 RRO 并返回要追加的文件，不改镜像。

```python
import build_r46_overlays
import marble_capsule

marble_capsule.build(directory / marble_capsule.OUTPUT)
build_r46_overlays.sign(directory, keystore, pins=marble_capsule.UNSIGNED)
additions = marble_capsule.signed_payloads(directory)
```

单独运行 `python3 -B marble_capsule.py` 只在本目录生成 `MarblePortCapsulePosition-unsigned.apk`，遇到同名文件会停止。`signed_payloads` 要求同目录的未签名包及 `signed/MarblePortCapsulePosition.apk` 均通过项目原有校验。将 `additions` 中唯一的 `overlay/MarblePortCapsulePosition.apk` 作为新增文件交给 product 的现有资源包归档流程，沿用同目录 RRO 的属主、权限和 SELinux 标签。保留 `MarblePortSystemUIR42.apk` 的 PIN 样式、`status_bar_padding_notch` 和 `MarblePanelOverlay.apk` 的面板设置。r59-connect 未包含独立的 R46 胶囊候选，无需叠加。

## 位置依据与验收

[既有记录](../HANDOFF_LINUX_ANTIGRAVITY.md) 中 94 px 状态栏的胶囊范围为 `[23, 94]`。按照片估计，孔上沿约在 18–20 px。沿用三个 `port-v36` 尺寸，竖屏上下间距合计仍为 51 px。图标内容区和胶囊同步上移 9 px，中心从 58.5 px 到 49.5 px，高度分别保持 43 和 71 px。胶囊预计覆盖 `[14, 85]`，上沿留出 4–6 px。1080 px 屏幕的开孔安全矩形仍为 x=512–568、y=0–94。横屏沿用原资源。

这些是离线几何推算。集成后仍需实机确认 SystemUI 选用了该覆盖，检查收起和展开时的孔边、左右图标、横屏以及锁屏 PIN 布局。
