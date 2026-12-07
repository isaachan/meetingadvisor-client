# 待办

- [x] **T1 · 从 meetingadvisor 迁入 gui/recorder/assets 并独立建仓**（2026-12-05）：用 `git filter-repo` 过滤历史，保留 `gui/`、`recorder/`、`assets/` 与 GUI workflows；版本从 `0.1.0` 重新开始；`latest.json` 移除 `min_supported`（强制升级改由 server 配置）。
- [x] **T2 · 配置新仓发布前置**（2026-12-05 完成）：三个 macOS 签名 secrets 已配置；仓库为 public；证书为未信任自签名 `MeetingAdvisor Self-Signed`，`build.sh` 改为按 codesigning policy 匹配并接受未信任身份；`GUI release` 已成功。
- [x] **T3 · 发布 gui-v0.1.0**（2026-12-05 完成）：`gui-v0.1.0` 已发布，包含 macOS/Windows 产物与 `latest.json`（不含 `min_supported`）；macOS 签名 `MeetingAdvisor Self-Signed`，`codesign --verify --deep --strict` 通过；旧仓 `gui-v0.1.x` release/tag 与 gui workflow 已删除。
- [ ] **T4 · 强制升级弹窗无法退出客户端**：触发 `update_required` 后，点弹窗「退出」或窗口关闭按钮都无法退出；需让两者都能正常退出（采集中仍走停止确认/等待排空），并补回归测试。
