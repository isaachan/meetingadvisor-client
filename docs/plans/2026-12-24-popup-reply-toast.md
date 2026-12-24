# 桌面弹窗 reply/toast 行为与视觉改造

> 2026-12-24，T98 / T99。本文落实用户确认后的方案；不改服务端、不 bump 契约。

## 背景与目标

- 非 reply 状态（status/notice）已自动消失 9s；本次保持 `x = 9s` 不变。
- reply 原实现为单张常驻卡，新 reply 会替换旧 reply；改为多条并存、各自手动关闭。
- reply 与 toast 目前外观完全一致，需区分 look & feel。

## 已确认决策

- reply：FIFO（旧→新从上到下），上限 `MAX_REPLIES = 4`，超出丢弃最旧的。
- 布局按屏幕可用高度从最新 reply 往回分配空间（newest-first），保证最新一条完整可见；放不下的更旧 reply 自动收起（关闭）。
- toast 仍位于 reply 下方，9s 自动消失，独立可关闭，最多 3 条（既有行为）。
- 点击弹窗主体仍只唤出主窗口，不关闭卡片。
- 不改服务端字段、不 bump 契约。

## T98 · 弹窗行为改造

- `PopupManager.reply_cards` 列表取代单个 `reply_card`；`_show_reply` 追加，不再替换。
- 新增纯函数 `fit_newest_first(heights, budget, keep_newest=...)` 计算可保留尾部卡片数与总高度。
- `_layout` 先刷新尺寸：reply 区按 newest-first 预算裁剪最旧卡片，剩余空间再给 toast（同样最新优先、放不下则收起）；再按 FIFO 自上而下排布。
- 关闭/裁剪按卡片身份从列表移除，避免误关其他卡片或递归重排。
- 更新 `test_popup.py` 与 `test_app_smoke.py` 断言，新增多条 reply、上限 4、关闭单条、预算裁剪与 `fit_newest_first` 回归。

## T99 · look & feel 区分

- reply 卡（`persistent=True`）：宽 440px、深色底 + 蓝色描边/强调，标题与正文常规字号，内部滚动，最大高 360px。
- toast（`persistent=False`）：宽 360px、更矮更轻的半透明底 + 中性描边，小字号，正文最大高度更小（内部滚动），保留关闭按钮。
- toast 左侧增加状态色点，按 `kind` 映射：running 绿、waiting/paused/draining 橙、ended 灰、auto_online.created/switched 蓝、switch_failed/binding_mismatch 红、authorization.notice 黄，未知用灰。
- 正文仍纯文本直出，不做 Markdown/文案拼接；不加图片资源。
- 新增样式/宽度/色点映射回归，更新 `docs/plans/desktop-notify/CLIENT.md` 的展示规则与验收项。

## 风险与验证

- macOS 原生窗口重设与多窗口重排：限制 reply 上限与屏高预算，按身份移除避免泄漏；真机复验全屏可见、不抢焦点、逐条关闭。
- 标准 macOS、Monterey、Windows 共用同一份 `gui` 弹窗实现，三端一起验证并发版。
- 每个任务提交前运行 `gui` 模块 ruff、pyright（`--pythonpath ../.venv/bin/python`）与单测。
