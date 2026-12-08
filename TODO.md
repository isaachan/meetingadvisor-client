# 待办

- [x] **T1 · 从 meetingadvisor 迁入 gui/recorder/assets 并独立建仓**（2026-12-05）：用 `git filter-repo` 过滤历史，保留 `gui/`、`recorder/`、`assets/` 与 GUI workflows；版本从 `0.1.0` 重新开始；`latest.json` 移除 `min_supported`（强制升级改由 server 配置）。
- [x] **T2 · 配置新仓发布前置**（2026-12-05 完成）：三个 macOS 签名 secrets 已配置；仓库为 public；证书为未信任自签名 `MeetingAdvisor Self-Signed`，`build.sh` 改为按 codesigning policy 匹配并接受未信任身份；`GUI release` 已成功。
- [x] **T3 · 发布 gui-v0.1.0**（2026-12-05 完成）：`gui-v0.1.0` 已发布，包含 macOS/Windows 产物与 `latest.json`（不含 `min_supported`）；macOS 签名 `MeetingAdvisor Self-Signed`，`codesign --verify --deep --strict` 通过；旧仓 `gui-v0.1.x` release/tag 与 gui workflow 已删除。
- [x] **T4 · 强制升级弹窗无法退出客户端**（2026-12-05 完成）：根因是 `ForcedDialog.closeEvent` 无条件 ignore，阻塞了 `QApplication.quit()`；现在退出/窗口关闭按钮都会先关闭弹窗再退出，Cmd-Q（QEvent.Quit）也会清理弹窗。补了 dialogs/app smoke 回归测试；gui 149 tests 通过，ruff/pyright 通过。
- [x] **T5 · 发布 gui-v0.1.1**（2026-12-07 完成）：`gui/pyproject.toml` 0.1.1，`GUI release` 成功；`gui-v0.1.1` 含 macOS/Windows 产物与 `latest.json`；macOS SHA256 匹配、`codesign --verify --deep --strict` 通过；包含 T4 退出修复。
- [x] **T6 · 沉淀客户端发版流程**（2026-12-07 完成）：新增 `.agents/skills/release/SKILL.md`，覆盖版本 bump、`GUI release` 触发/观察、产物与 `latest.json`/macOS 签名验证，以及签名证书和版本倒挂的排错。
- [x] **T7 · 在 `AGENTS.md` 补充项目 skills 加载说明**（2026-12-07 完成）：新增“技能（Skills）”一节，说明 `.agents/skills/<name>/SKILL.md` 的加载方式，并登记现有 `release` skill。
- [x] **T8 · Windows 关窗不再拒绝，改为干净停止采集并退出**（2026-12-07 完成）：平台策略 `close_while_capturing()` 在 Windows 由 `'block'` 改为 `'quit'`；`MainWindow.closeEvent` 采集中收到关闭时隐藏窗口并复用 `_begin_clean_quit()`（先 `do_stop_capture`，有界等待 `_quit_timer` 后退出），不再把提示写到隐藏 label；macOS/generic 仍保持隐藏继续采集。更新 platforms/app smoke 测试与 DESIGN/README/windows README；gui 150 tests、ruff、pyright 通过。
- [x] **T9 · 托盘图标不可靠导致最小化“消失”**（2026-12-07 完成）：`TrayIcon` 不再在构造时一次性锁存 `isSystemTrayAvailable()`，新增 `ensure_visible()` 动态检查并在图标未显示时重试（5s 定时器，显示成功后停止）；`changeEvent` 仅在托盘确实可用时最小化收进托盘，否则回退为原生最小化到任务栏。首次提示在 Windows 补充“图标可能在右下角 `^` 溢出区”。补 tray/app smoke 回归测试；gui 151 tests、ruff、pyright 通过。
- [x] **T10 · 会话在正常上传却显示红色**（2026-12-07 完成）：状态判定改为以 loopback 上行作为“已连接”的唯一依据，mic 降为辅助源（其断连/状态未知不再打红）；采集中 loopback 正常时忽略 advisor `/gui/sessions` 轮询抖动与残留 error，不再覆盖成“服务暂时不可达/红色”；健康 stats 到达时清空残留 error。补 offline/stale-error/mic 断连回归测试；gui 153 tests、ruff、pyright 通过。
- [x] **T11 · 发布 gui-v0.1.2**（2026-12-07 完成）：`gui/pyproject.toml` 0.1.2，`GUI release` 成功；`gui-v0.1.2` 含 macOS/Windows 产物与 `latest.json`（不含 `min_supported`）；macOS SHA256 匹配、`codesign --verify --deep --strict` 通过；包含 T8-T10 的关窗/托盘/状态修复。
- [x] **T12 · 修复自动更新下载完成后误报平台不支持**（2026-12-08 完成）：根因是 `Updater` 未创建默认平台安装器，macOS/Windows 下载完成后均报错；现在按平台延迟创建并复用同一安装器完成 prepare/commit。新增默认安装器复用及自定义安装器回归测试，确认修复前可复现原报错；gui 155 tests、ruff、pyright（显式指定项目 `.venv` Python）通过。旧客户端需手动覆盖安装修复版一次。
