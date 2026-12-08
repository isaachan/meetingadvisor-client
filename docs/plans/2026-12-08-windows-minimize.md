# T28 · Windows 最小化不可用（窗口闪一下后保持原样）

## 现象与初步定位

用户反馈：Windows 上点主窗口最小化，窗口没有缩小/收起，只闪一下后保持原样，最小化等于不可用。关闭（×）未同时反馈异常。

`MainWindow.changeEvent()` 在 `WindowStateChange` 且 `isMinimized()` 时，会立刻清除 `WindowMinimized` 并 `hide()` 收进托盘；`_on_app_state()` 又会在应用处于 `ApplicationActive` 且窗口已隐藏时 `showNormal()`。在 Windows 上，最小化触发的状态变更、清除最小化与隐藏可能被后续激活事件重新显示，表现为“闪一下又回来”，且窗口并不在任务栏最小化。该策略源自最小化收托盘（T9），但 T18 已让 macOS 回到原生最小化，Windows 的这条路径仍未真机验收。

## 实现任务（一个完整提交）

- [x] 移除 `changeEvent()` 里的“清除 `WindowMinimized` + `hide()`”分支：最小化一律交给系统原生行为，Windows 留在任务栏，macOS 留在 Dock。
- [x] `_on_app_state()` 仅在非托盘策略平台（macOS）恢复关闭后隐藏的窗口；Windows/generic 只从托盘恢复，避免激活事件把最小化或隐藏到托盘的窗口弹回。
- [x] 保留关闭（×）语义：Windows 有托盘时隐藏到托盘、无托盘时退回任务栏最小化；macOS 隐藏后由 Dock/菜单栏恢复。托盘仍用于状态、连接/断开、设置与退出。
- [x] 更新 GUI/Windows 文档与 DESIGN 的小化语义，补充原生最小化、激活不自动恢复、托盘恢复的回归，运行 gui ruff/pyright/单测。

## 验收

Windows 真机点最小化应正常进入任务栏，窗口不闪回、不消失；从任务栏恢复后连接状态不变。关闭（×）仍按托盘策略隐藏并可恢复。macOS 最小化与本轮前一致。

## 验证结果（2026-12-08）

- 代码路径：删除 `changeEvent()` 的托盘拦截后，`showMinimized()` 不再被撤销，`_hidden_to_tray` 保持 `False`；`_on_app_state()` 增加 `not platforms.minimize_to_tray()` 条件，托盘平台激活时不再自动 `showNormal()`。
- 回归：覆盖托盘平台原生最小化后应用激活仍保持最小化、关闭隐藏到托盘后激活不弹出且托盘「打开会参谋」可恢复、macOS 关闭隐藏后激活恢复、无托盘关闭退回任务栏最小化。
- 本机为 macOS，无法直接复现 Windows 现象；Windows 侧以平台策略与状态机单测覆盖，待真机验收任务栏行为。
