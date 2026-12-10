# gui-v0.1.9

- 版本：0.1.9
- Commit：`04c0b3b`（功能内容基线；版本与说明提交见 tag `gui-v0.1.9`）
- 上一版本：`gui-v0.1.8`
- 时间：2026-12-10T16:40:59+08:00

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| recorder | 0.1.0 | 否 |
| gui | 0.1.9 | 是 |

## 变更

### 新功能

- 强制升级弹窗的「打开下载页」兜底地址由 GitHub Releases 改为官网 `http://meetingadvisor.nioint.com/#download`，README 同步。

### 修复

- 修复 Windows 自动更新后启动崩溃：冻结包在 `importlib.metadata` 取不到 `gui-*.dist-info` 时，版本读取会抛 `PackageNotFoundError` 打断整个启动。改为 pyproject → metadata → `_MEIPASS` 直扫 dist-info → 构建期烘焙 `gui._build_version` → `0.0.0` 的多级回退；macOS/Windows 构建脚本在 PyInstaller 前生成版本模块，启动不再因版本元数据缺失而失败。
- 状态与悬停文案调整：状态标签改为「等待开会 / 已上线」，麦克风悬停提示「已开启」，会话失效错误提示改为「请回飞书重新上线」，同步更新相关测试断言。

### 重构 / 测试 / 文档

- 新增 8 项版本读取回退回归，同步更新 GUI 单测与托盘测试断言。
- 记录 Windows 自动更新后版本元数据崩溃的根因与实现文档。

### 其他

- 无。

## 升级与迁移

- 自动更新可用，无需手动覆盖安装。
- `latest.json` 结构与 `GUI_MIN_SUPPORTED` 策略不变；本次无契约变更。
- 下载页现在指向官网下载区。

## 已知问题

- T44 修复以单测与构建脚本覆盖，Windows 真机需在下一版产物复测自动更新后的启动。

## 验证

- 本地测试：`gui` 203 tests，ruff、pyright 通过。
- CI：`GUI release`（含 `quality` 门槛）结果。
- 产物：sha256 校验、macOS `codesign --verify --deep --strict` 结论。
- e2e：未运行。
