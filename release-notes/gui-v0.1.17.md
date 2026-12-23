# gui-v0.1.17

- 版本：0.1.17（Windows / 标准 macOS / Monterey 统一）
- 实现 Commit：`1201c51`；正式产物以发布 tag 对应提交为准
- 上一版本：`gui-v0.1.16`
- 时间：2026-12-23T09:17:10+08:00

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| recorder | 0.1.0 | 否 |
| gui（Windows / 标准 macOS / Monterey） | 0.1.17 | 是 |

## 变更

### 新功能

- 无。

### 修复

- 修复 macOS 收到桌面通知即崩溃的问题：避免给通知弹窗同时设置互斥的 `NSWindowCollectionBehaviorCanJoinAllSpaces` 与 `NSWindowCollectionBehaviorMoveToActiveSpace`，防止 AppKit 抛出未捕获异常导致进程退出。
- 修复本地 macOS 构建在修改 `Info.plist` 后未重新签名、导致签名失效和 TCC 无法申请权限的问题；本地构建优先使用稳定自签身份，无证书时重新做合法 ad-hoc 签名。

### 重构 / 测试 / 文档

- 补充弹窗 collection behavior 组合单测。

### 其他

- 无。

## 升级与迁移

- Windows、标准 macOS 与 Monterey 使用同一版本；Monterey 继续保持手动覆盖安装，不接入标准版自动更新。
- 已安装 0.1.16 的 macOS 客户端会在收到通知时崩溃，建议尽快升级到 0.1.17。
- 不修改服务端最低版本策略，不涉及契约变更。

## 已知问题

- 桌面通知的 macOS 全屏真机交互（跨 Space/全屏置顶、不抢焦点）仍待验收；Windows 弹窗行为单列验收。
- 飞书 Rooms 个人会议室本版不支持。

## 验证

- 本地测试：GUI 281、recorder 81、Monterey 41 项单测通过；三个模块 ruff/pyright 与原生 helper 编译通过。
- CI：`GUI release`（含 `quality` 门槛）结果待构建后核验。
- 产物：sha256 校验、两个 macOS `codesign --verify --deep --strict` 结论待构建后核验。
- e2e：未运行。
