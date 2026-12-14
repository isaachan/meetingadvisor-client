# 正式版 macOS 15/26 兼容修复

## 已确认的故障

用户提供的两份 `sck_capture` IPS 均来自 macOS 15.8.3（24H241，arm64，VirtualMac2,1）。0.1.10 正式包的 helper 在加载阶段因缺少 `/usr/lib/swift/libswift_DarwinFoundation3.dylib` 崩溃，报告明确说明二进制为 macOS 26.0 构建。补充屏幕录制与辅助功能权限后的第二轮故障相同。GUI 丢弃非 JSON stderr，并等待满 20 秒后仅报告 timeout；mic 源尚未启动。

## 边界与任务

- T59：在现有 `gui/` 修复构建，以 macOS 15.0 / arm64 为正式包基线，保留 ScreenCaptureKit；同一包在 15 与 26 验证。两个 Swift helper 显式指定部署目标。检查整个冻结包的原生文件与动态库依赖，按检查结果固定兼容依赖。借鉴 Monterey 已有工具与兼容依赖，不修改其后端、运行目录或安装包。
- T60：保留有界的 helper 原始 stderr；启动阶段提前退出或收到终止事件立即唤醒等待，报告真实失败原因。正常启动、无响应超时和静音重启保持原有语义。每个任务完成并通过 ruff、pyright 和对应模块单测后独立提交。
- T61：从已提交代码构建候选包，验证整包、签名、冻结 Python/Qt/PortAudio 与两个 helper；在可用的 15 和 26 环境验收。启动/组件检查与真实会议、权限申请、双路采集和静音切换分别记录，未执行的检查不得标为通过。

不调整服务端契约、最低支持版本策略、Windows 构建依赖或 Monterey 更新策略。当前先完成本地候选包；正式发布使用独立的 release 流程与新版本，不覆盖已发布的 0.1.10。

## 验证记录

### T59

- macOS 构建环境移到 `gui/build/venv-macos`，使用 CPython 3.11 与独立锁定依赖；复用 Monterey 已验证的 PySide6 Essentials / shiboken6 6.9.3。保留开发环境、Windows 依赖与 Monterey 后端。
- 两个 helper 的 Mach-O 最低系统均为 15.0，已移除缺失 Swift 库的强依赖；整个冻结包 42 个原生文件均符合基线。检查器还验证 arm64、包外依赖、已观察到的缺失库强依赖、坏链接与 plist 基线。
- GUI 211 项（含新增 7 项包检查回归）、recorder 62 项通过；Python 3.14 开发环境及 Python 3.11 / Qt 6.9.3 的兼容环境均已验证相关模块。正式 macOS runtime 不携带 NumPy，跨平台 recorder 单测中依赖 NumPy 的 Windows 用例在含开发依赖的环境运行；固定正式依赖环境另跑 10 项 macOS mic/mute 用例通过。两模块 ruff、pyright 通过。
- 初步实际包在宿主 macOS 26.6.2 / arm64 的离线检查通过：冻结 Python 3.11.15、Qt 6.9.3、PortAudio、CA 文件、SCK runtime 与静音判断样例。该检查不申请采集权限、不访问凭据、网络或自启；最终候选包从 T60 提交后重建并按 T61 记录。

### T60

- 用独立的启动完成信号区分正常开流、helper 提前退出、error/stopped 与仍存活但未响应；提前退出不再等待 20 秒。记录实际观察到的退出码与有界的 8 KiB stderr 尾部，超时后的主动 kill 不伪装成原始故障码。
- 首次启动、恢复与静音重启复用同一等待逻辑；重新启动时清除旧格式，关闭进程管道并回收已终止子进程。畸形 JSON、非对象 JSON 和非法 UTF-8 不再使状态读取线程提前异常。
- 新增 9 项真实子进程测试：dyld 文本错误及时返回且原文入日志、无输出退出（包括码 0）、error/stopped 提前唤醒、真正无响应超时、stderr 上限、畸形状态后的正常启动/恢复、恢复失败无错误 gap_end，以及格式错误。
- recorder 全量 71 项、GUI 全量 211 项通过；两模块 ruff、pyright 通过。原有静音自动重启用例通过。

### T61：候选包与目标系统运行时

- 源码提交：`24575a52397d2de6c0e141877377ab1f79ec170d`，构建前工作区干净。内部候选包仍为 0.1.10，不替换线上发布资产，也不触发正式发布。
- 产物：`gui/dist/macos/MeetingAdvisor-macos-arm64-v0.1.10-macos15-candidate-24575a5.zip`；31,115,056 字节；SHA-256 `c5cc8e95fe6e220ad0f9f3b8d0fb8832aab29f8a2305f5012941d2109646b8cd`。构建信息、原生文件扫描及宿主/VM 原始 JSON 冒烟报告在同目录。
- 宿主 macOS 26.6.2 / arm64：实际包以及最终 zip 重新解包后的严格深度签名、42 个原生文件检查、冻结包离线冒烟均通过；签名身份 `MeetingAdvisor Self-Signed`。
- UTM macOS 15.8.3（24H241）/ arm64：通过仅绑定宿主 VM 网桥、限制为该 VM IP 的临时 HTTP 服务传入同一 zip；下载 SHA-256 与严格深度签名通过。实际冻结 Python 3.11.15 / Qt 6.9.3、PortAudio、CA 文件、SCK runtime 与静音判断样例均通过，终端输出 `MACOS15_RUNTIME_OK`；原来的 dyld 缺库启动错误不再发生。原始 `vm-smoke-report.json` 已回传到宿主产物目录；临时服务已关闭。
- 已在 VM 确认旧进程最近一次采集已结束后退出旧进程，备份旧 App 到 `~/Downloads/MeetingAdvisor-macos15-candidate-24575a5/backups/MeetingAdvisor-before-candidate-20261214-205309.app`，安装新包至 `/Applications/MeetingAdvisor.app`。替换前后 config/credentials 的校验一致，仅输出 `CONFIG_PRESERVED`，未输出凭据内容。正常启动保留登录并显示灰圈主页；未修改 Monterey App。UTM 输入捕获开关已恢复原状态。
- 已请用户在该 VM 上线测试会议，手动处理系统麦克风授权并验证静音切换与双方字幕。此项以及新包在 macOS 26 的真实会议仍未记录为通过，T61 暂不勾选完成。

### T61：绿色电平修复候选包

- 用户复测首包确认圆圈切换正确、loopback 收音正常；开麦说话时绿色电平导致 mic 未知，另以 T62 修复。
- 从干净提交 `9dbf219a9915a00934f09b241878a2f5c9700034` 重建标准包，仍为内部 0.1.10 候选版。产物 `gui/dist/macos/MeetingAdvisor-macos-arm64-v0.1.10-macos15-candidate-9dbf219.zip`，31,118,110 字节，SHA-256 `375bd7fee73d085691aef24d4ec55dd80ff4054b4271f13a12db96cc3daee233`。构建信息与宿主/VM JSON 报告以 `9dbf219` 后缀独立保留，旧 zip 保留。
- 42 个原生文件兼容性检查、签名检查及宿主 macOS 26.6.2 冻结包检查通过；最终 zip 重新解包后签名与离线运行时检查通过，包内 helper 的全绿色、紧凑绿色、红绿冲突与缺失锚点样例通过。
- 用户确认测试会议已结束后，在 UTM macOS 15.8.3 下载同一 zip，校验 SHA-256、严格深度签名，运行冻结包及上述 4 种原生样例，通过后才替换 App。终端输出 `MACOS15_RUNTIME_GREEN_FIXTURES_OK`、`CANDIDATE_INSTALLED CONFIG_PRESERVED`。正常窗口再次显示灰圈，未退出登录；配置与凭据校验一致，未输出内容。
- 本轮旧候选包备份为 `~/Downloads/MeetingAdvisor-macos15-candidate-9dbf219/backups/MeetingAdvisor-before-candidate-20261214-211614.app`，首次原版备份保留。临时传输服务已停止，UTM 控制台恢复原显示方式，输入捕获保持关闭。未发布、未 push。
- 2026-12-14 用户针对连续说话产生绿色覆盖、两次静音/开麦以及本机字幕连续/静音停止的复测回复“这次没问题了”。结合上一轮确认的圆圈切换和 loopback 收音，macOS 15 本轮真实会议验收通过。此结论依据用户现场反馈，未额外收集音频或字幕内容；macOS 26 新包真实会议尚未验收，因此 T61 继续保留待办。

### T61：同包安装到 macOS 26 laptop

- 应用户要求，将 macOS 15 现场通过的 `9dbf219` 同一 zip 安装到宿主 laptop（macOS 26.6.2）。安装前再次核对 SHA-256 `375bd7fee73d085691aef24d4ec55dd80ff4054b4271f13a12db96cc3daee233`，确认 MeetingAdvisor 无运行进程；解包后及安装后严格深度签名通过。
- 安装位置 `/Applications/MeetingAdvisor.app`。旧版保存在 `/Users/kai.han/Downloads/MeetingAdvisor-macos26-candidate-9dbf219-20261214-212222/MeetingAdvisor-before-candidate.app`，替换前后配置与凭据校验一致，未输出内容。
- 对实际已安装 App 的离线冻结运行时检查通过：Python 3.11.15、Qt 6.9.3、PortAudio、CA 文件、SCK runtime 和静音判断。已正常启动并从 UI 确认灰圈主页，登录保留。宿主安装及运行时 JSON 报告保留在产物目录。
- 已请用户在 laptop 上验证开会绿圈、双方字幕、说话绿色电平及两次静音/开麦；2026-12-14 用户针对这些项目回复“都没有问题”。同一候选包在 macOS 15.8.3 VM 与 macOS 26.6.2 laptop 的本轮真实会议验收均通过，T61 完成。结论依据用户现场反馈；未额外收集音频或字幕内容，未将设备切换、休眠恢复等未执行场景记为通过。未发布或 push。
