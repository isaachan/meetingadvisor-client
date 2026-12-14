# gui-vX.Y.Z

- 版本：X.Y.Z
- Commit：`<short sha>`
- 上一版本：`gui-v<LAST>`
- 时间：<ISO 8601, +08:00>

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| recorder | <version> | 否 |
| gui（Windows / 标准 macOS / Monterey） | X.Y.Z（统一） | 是 |

## 变更

### 新功能

- ...

### 修复

- ...

### 重构 / 测试 / 文档

- ...

### 其他

- ...

## 升级与迁移

- 自动更新可用性、需手动覆盖安装的情况、`GUI_MIN_SUPPORTED` / 契约版本影响；无则写“无”。

## 已知问题

- 无。

## 验证

- 本地测试：`recorder` / `gui` / `monterey` 的 ruff、pyright、unittest 结果。
- CI：`GUI release`（含 `quality` 门槛）结果。
- 产物：sha256 校验、两个 macOS `codesign --verify --deep --strict` 结论。
- e2e：如运行则写结论，否则写“未运行”。
