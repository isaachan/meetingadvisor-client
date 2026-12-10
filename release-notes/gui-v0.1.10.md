# gui-v0.1.10

- 版本：0.1.10
- Commit：`2703c22`（功能内容基线；版本与说明提交见 tag `gui-v0.1.10`）
- 上一版本：`gui-v0.1.9`
- 时间：2026-12-10T17:13:51+08:00

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| recorder | 0.1.0 | 否 |
| gui | 0.1.10 | 是 |

## 变更

### 新功能

- 无。

### 修复

- Windows exe 图标改为与 macOS 一致的品牌图标：此前 `build.ps1` 未传 `--icon`，PyInstaller 嵌入默认 Python 图标（蛇+磁盘），而托盘走运行时图标所以正常。新增 `make_ico.py` 从共享 `assets/icon.png` 生成 16–256 多分辨率 `.ico`，打包前生成并传入 `--icon`。

### 重构 / 测试 / 文档

- 新增 ICO 目录解析回归。
- 新增单实例运行与新旧版本并存保护的实施方案文档（T45，待实施）。

### 其他

- 无。

## 升级与迁移

- 自动更新可用，无需手动覆盖安装。
- `latest.json` 结构与 `GUI_MIN_SUPPORTED` 策略不变；本次无契约变更。

## 已知问题

- Windows 品牌图标以构建脚本与 ICO 解析单测覆盖，需在下一版 Windows 真机产物验收 exe 图标。
- 单实例/新旧版本并存保护（T45）仅完成方案文档，尚未实现。

## 验证

- 本地测试：`gui` 204 tests，ruff、pyright 通过。
- CI：`GUI release`（含 `quality` 门槛）结果。
- 产物：sha256 校验、macOS `codesign --verify --deep --strict` 结论。
- e2e：未运行。
