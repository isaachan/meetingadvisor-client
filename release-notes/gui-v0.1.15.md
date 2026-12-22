# gui-v0.1.15

- 版本：0.1.15（Windows / 标准 macOS / Monterey 统一）
- 实现 Commit：`9a6d506`；正式产物以发布 tag 对应提交为准
- 上一版本：`gui-v0.1.14`
- 时间：2026-12-22（Asia/Shanghai）

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| recorder | 0.1.0 | 否 |
| gui（Windows / 标准 macOS / Monterey） | 0.1.15 | 是 |

## 变更

### 修复

- 自动上线会话在开始采集前停止自动上线用的本机在会检测器，采集结束后再按需恢复；避免它与采集 mic 源自带的检测器并发抢占辅助功能/UIA/屏幕截图资源。修复自动接管的会议中 mic 一直灰色、状态圆圈常红的问题。
- mic 检测器的读数异常、过期或已停止（以及 Monterey 音频路由不可用）时，不再把正在正常上传的 loopback 会话判定为红圈；真实未开会仍按原有逻辑显示「等待开会」。mic 图标本身仍如实反映检测结果。

### 重构 / 测试 / 文档

- 补充自动上线检测器生命周期回归，以及 mic 检测器异常时按 loopback 回退颜色的回归。
- 客户端 `GUI release` 改为仅人工 `workflow_dispatch` 触发；`AGENTS.md` 增加服务端变更约束。

## 升级与迁移

- Windows、标准 macOS 与 Monterey 使用同一版本；Monterey 继续保持手动覆盖安装，不接入标准版自动更新。
- 不修改服务端最低版本策略，不涉及契约变更。

## 已知问题

- 本版本修复依赖真实自动上线会议的复测确认；“自动接管时 mic 灰色 / 圆圈常红”尚未在目标设备完成端到端验收。
- 只能确认本机飞书在会，不能确认目标会议或账号；多设备限制仍按服务端 T74 known issue 处理。
- 飞书 Rooms 个人会议室本版不支持。

## 验证

- 本地测试：GUI 244、recorder 74、Monterey 41 项单测通过；三个模块 ruff/pyright 通过。
- CI：`GUI release`（含 `quality` 门槛）结果待构建后核验。
- 产物：sha256 校验、两个 macOS `codesign --verify --deep --strict` 结论待构建后核验。
- e2e：未运行。
