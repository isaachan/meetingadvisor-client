# gui-v0.1.7

- 版本：0.1.7
- Commit：`6691425`（功能内容基线；版本与说明提交见 tag `gui-v0.1.7`）
- 上一版本：`gui-v0.1.6`
- 时间：2026-12-09T17:02:03+08:00

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| recorder | 0.1.0 | 否 |
| gui | 0.1.7 | 是 |

## 变更

### 新功能

- 无。

### 修复

- 会议录音按 session 分目录保存：此前 GUI 采集把 `loopback.wav`/`mic.wav` 直接写到 `recorder/audio/` 根目录，每场会议覆盖上一场；改为 `recorder/audio/<session_id>/`，与 recorder CLI 布局一致，新会议不再覆盖上一场的录音文件。

### 重构 / 测试 / 文档

- 补充不同 session 落到不同目录的回归测试；E2E 断言同步更新为按 session 目录校验产物。

### 其他

- 无。

## 升级与迁移

- 自动更新可用，无需手动覆盖安装。
- `latest.json` 结构与 `GUI_MIN_SUPPORTED` 策略不变；本次无契约变更。
- 录音保存路径变化仅影响新产生的录音；旧版本已写入根目录的历史录音不受影响，也不会被自动迁移。

## 已知问题

- 无。

## 验证

- 本地测试：`recorder` 60 tests、`gui` 195 tests，ruff、pyright 通过。
- CI：`GUI release`（含 `quality` 门槛）结果。
- 产物：sha256 校验、macOS `codesign --verify --deep --strict` 结论。
- e2e：未运行。
