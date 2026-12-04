# 待办

- [x] **T1 · 从 meetingadvisor 迁入 gui/recorder/assets 并独立建仓**（2026-12-05）：用 `git filter-repo` 过滤历史，保留 `gui/`、`recorder/`、`assets/` 与 GUI workflows；版本从 `0.1.0` 重新开始；`latest.json` 移除 `min_supported`（强制升级改由 server 配置）。
- [ ] **T2 · 配置新仓发布前置**（人工）：在 `meetingadvisor-client` 添加 macOS 签名 secrets、确认仓库 public、运行 `GUI release` 验证一次构建。
- [ ] **T3 · 发布 gui-v0.1.0**：确认 `GUI release` 产物与 `latest.json` 可用；旧仓 `gui-v*` release 与 gui workflow 已删除。
