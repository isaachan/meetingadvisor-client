# T63 · 三包同步构建与发布

## 范围

- 一个实现任务：调整构建脚本、发布/质量 workflow、清单生成与回归检查，并同步 AGENTS.md、release skill 和安装说明；验证后独立提交。
- 发版动作另按 release skill 执行，不作为 TODO task。目标版本 0.1.11；版本 bump 与版本说明独立提交。

## 决策

- GUI 版本唯一来源为 `gui/pyproject.toml`。任何改动交付时三个客户端包一起 bump、一起发布；未改变的平台也从同一提交重新构建，不单发某个平台。
- 同一个 `gui-vX.Y.Z` Release 包含 `MeetingAdvisor-windows-x64-vX.Y.Z.exe`、`MeetingAdvisor-macos-arm64-vX.Y.Z.zip`、`MeetingAdvisorMonterey-macos-arm64-vX.Y.Z.zip`。
- 清单保留标准版资产键 `macos-arm64`，新增 `macos-monterey-arm64`；精确匹配完整文件名，拒绝缺包、重包、错版本与未知包。清单只含 version/assets/notes_url，不含 min_supported。
- Monterey 继续独立 App、Bundle ID、数据目录和手动更新；正式构建必须有稳定签名身份。原有带 rN 文件名仅作为本地兼容测试构建保留。
- 发布必须等待三个模块的质量检查、Monterey 原生 helper 检查与三个包构建全部成功，之后一次性创建 Release。已有 tag/release 不改。

## 验证

- 每次代码提交前运行三个模块 ruff、pyright、单测；增加清单生成回归，覆盖资产覆盖风险和发布阻断场景。
- 检查 workflow 语法、shell 语法、skill 元数据；发布后核对三个资产的版本、sha256/size、Release body、tag commit、两个 macOS 包的签名和最低系统要求。
- 沿用已有 macOS 15/26 同包会议验收与 Monterey VM 双源反馈；Monterey 真机、设备切换与休眠恢复仍保留为 T49 剩余验收，不将本次构建检查当作新会议验收。

## 实现检查结果

- 清单生成回归 6 项包含标准更新器不会选中兼容包、三包哈希/大小、缺包、重复包、错版本/测试修订名和空包阻断；GUI 全量 217 项、recorder 74 项、Monterey 40 项通过。
- 三模块 ruff/pyright 通过；GUI 217 项另在锁定 Python 3.11 / Qt 6.9.3 的 Monterey 环境通过。
- 变更的 workflow 通过 actionlint；两个构建脚本通过 sh -n；release skill 通过 skill-creator quick_validate。
- 标准 macOS 包的 plist 短版本与构建版本统一读取 GUI 版本；Monterey 正式构建固定无 rN 的资产名，并要求稳定签名。

## T64 · 正式构建补充验证

- 本地正式构建发现 PyInstaller 不提供 CFBundleVersion 默认值；标准包改为显式新增两个版本字段，Monterey spec 也显式提供 CFBundleVersion。两种包的扫描器接收 --version，在构建时拒绝字段缺失或与 GUI 版本不同。各新增一项回归。
- 两个本机 0.1.11 包重建通过：42 / 116 个原生文件兼容扫描、稳定身份签名、冻结运行时检查与两个 plist 版本字段检查通过。
- GUI 218、Monterey 41、recorder 74 项单测及三模块 ruff/pyright 通过，workflow actionlint、shell 语法通过。
- 发布复用普通模块质量 workflow，但 Monterey 检查在 macOS 构建 runner 内执行；普通 push/PR 仍保留独立 Monterey 检查，发布时跳过重复 job。发布仍等待全部检查与三个包构建成功后才创建 Release。
- 首次发布流水线在 macOS 构建排队期间取消，未创建 0.1.11 tag/release；修复提交后按同一目标版本重新触发完整三包构建。
