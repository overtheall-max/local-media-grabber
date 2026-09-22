# 视频下载 项目需求确认

BRIEF_VERSION=v8
PROJECT_ID=local-media-grabber
CREATED_AT=2026-09-21T20:52:48+08:00
LAST_UPDATED=2026-09-21T20:58:08+08:00

本文件保存整个项目长期有效的需求、约束和已确认决定。子 Agent 应先调查能够从文件、环境和资料中查明的事实，再把真正需要用户选择的问题按依赖分批提出；只在这里保留归纳后的结论，不复制聊天全文。

## 用户最初提供的需求（历史输入，当前范围以文末第 1–8 节为准）

创建请求：创建新项目“视频下载”，详细细节与要求以用户提供的 Local_Media_Grabber_Technical_Roadmap.md（v0.1，2026-09-21）为输入。

### 来源与授权边界

- 完整原件保存在 `project_materials/local_only/Local_Media_Grabber_Technical_Roadmap.md`，仅本地留存且不修改；原始位置为 `/Users/burningwithmydream/Downloads/Local_Media_Grabber_Technical_Roadmap.md`。
- 原件 SHA-256：`1c9c543defd26d8861e32f0ee2e8f7d5a50fca1c171e70456ca0df1b152519ee`。以下为需求索引，细节、示例接口、字段和命令目标仍以完整原件为准。
- 本轮用户授权创建目录、需求/方案草案、工作流记录、Git 与私有 GitHub 仓库；原件第 33–34 节是未来开发提示词和任务模板，不是本轮实施命令。

### 产品目标与交付

- 本地自用媒体解析、嗅探、下载与整理工具，最多分享给熟悉朋友；不做 App Store、公开 SaaS 或公共账号池，不上传登录凭证。
- URL 统一入口：解析标题/封面/格式/字幕/播放列表，用户选择后下载、必要时合并、校验并保存。
- 成熟站点优先 yt-dlp；不支持或解析失败时，由真实 Chromium 正常加载页面、用户正常登录/播放，观察媒体请求；支持普通 MP4、HLS、DASH 和音频。
- 长期支持单视频、播放列表、批量队列、失败重试、暂停/取消、断点恢复、历史记录。不得承诺全站永久兼容、将可播放等同可保存或将分片下载成功等同文件完成。

### 架构、模块与接口约束

- 固定主路线：Python Core + yt-dlp Adapter + Playwright/Chromium/CDP + Network Collector + Media Detector + Manifest Analyzer + RequestContext + Task Manager + SQLite + FFmpeg/ffprobe + DRM Detector。
- yt-dlp 优先 Python API、结构化参数和 progress hook，统一结果与错误并记录版本；probe/extract 尽量仅 metadata，download 才写媒体。UI 不直接调用解析器或 subprocess。
- URL Router 负责规范化、有效性、网页/直链/播放列表识别，输出 YT_DLP / DIRECT_MEDIA / BROWSER_SNIFFER / INVALID。
- Playwright 管理浏览器生命周期和独立 Profile，CDP 观察 Network 的 requestWillBeSent、responseReceived、loadingFinished、loadingFailed；WebSocket 和 Service Worker 深度支持可后置。
- Collector 保留 URL、method、status、请求/响应头、MIME、resource type、initiator、timestamp、page URL；Detector 综合 URL/MIME/有限响应体识别并过滤图片、CSS、JS、广告遥测与重复碎片，不仅按扩展名。
- MediaCandidate 保存来源、媒体类型、上下文、发现时间、分辨率/码率/编码与 DRM 信息；RequestContext 保存必要 headers、cookies、referer、origin、user-agent，默认仅内存使用，不能只传媒体 URL。
- HLS 分析 master/variant、分辨率、带宽、codecs、音轨/字幕组和加密标记；DASH 分析 Period/AdaptationSet/Representation、BaseURL、音视频属性及 ContentProtection。
- DRM 结果为 NO_DRM / POSSIBLE_DRM / CONFIRMED_DRM / UNKNOWN；检测 Widevine、PlayReady、FairPlay 等信号和 yt-dlp 提示。确认 DRM 后置 DRM_BLOCKED 并说明原因，不实现绕过或未授权访问。
- 下载分普通 HTTP（GET/Range/.part/重试/速度）、yt-dlp 和 HLS/DASH 成熟工具路径；优先直接保存 > stream copy/remux > 转码，转码必须显式提示；临时文件成功后改名，不覆盖原始媒体。

### 状态、存储与可靠性

- 正常状态 CREATED → RESOLVING → READY → QUEUED → DOWNLOADING → POST_PROCESSING → VERIFYING → COMPLETED，不得跳过后处理状态和校验。
- 异常状态 FAILED / CANCELLED / PAUSED / DRM_BLOCKED / AUTH_REQUIRED / EXPIRED / UNSUPPORTED；Task Manager 统一调度、并发、取消、重试、恢复、持久化和 UI 进度。
- SQLite 保存 downloads、playlists、playlist_items、media_candidates；原件第 8 节为字段基线。媒体候选第一版不持久化敏感 headers，Cookie 不长期明文入库。
- 播放列表先 metadata，再勾选条目生成独立子任务；父任务按子任务汇总，单条失败不影响其余，支持仅重试失败项。
- 建议最大下载并发 2–3、列表默认 2，后续可配置。timeout/reset/5xx/临时 CDN 或 DNS 错误可指数退避 1/2/4/8 秒并设上限；401/403/DRM/不支持/权限/磁盘不足/登录失效不自动重试。
- 错误区分 URL、不支持、认证、拒绝访问、媒体不存在、manifest、DRM、token 过期、下载、FFmpeg、验证、磁盘、权限、取消。UI 给简明错误和可展开脱敏详情，不直接倾倒 traceback。
- 文件名默认 title.ext；列表 playlist_title/001 - title.ext，处理非法字符、空字符、路径长度和 macOS 冲突；任务唯一 ID 串联状态和结构化日志。
- 日志含 task_id、engine、host、状态、错误、进程返回码和 FFmpeg stderr 摘要；禁止默认记录 Cookie/Authorization/密码/session token/Profile，URL 中令牌亦需在设计中审查。

### UI、环境和隐私

- 第一阶段推荐 Python + FastAPI 本地 HTTP API + 简单 Web UI；只监听 127.0.0.1，采用本地随机 session token、Origin 检查与 CSRF 防护。
- 首页、分析结果/真实格式选择、播放列表勾选、嗅探结果、队列和历史；下载/合并/校验阶段分别显示。第一版不追求美化，原生 GUI/Tauri/Electron 留待以后。
- Profile 独立管理、显示站点和上次使用时间、支持打开和清除登录数据，不跨平台自动共享、不复制朋友登录态；持久化敏感数据优先考虑 macOS Keychain。
- 外部 URL/标题/文件名/headers/manifest/响应均不可信；防路径穿越、命令注入、恶意重定向、CSRF 和越界覆盖。禁止 URL 拼 shell=True、未知二进制自动下载执行、删除用户目录和无备份数据库迁移。
- 推荐源码按 router/engines/drm/tasks/db/api/utils 分层，frontend/tests/runtime/downloads 分离；原件第 17 节目录仅为拟议结构，不在创建阶段生成空模块。
- 记录 Python、yt-dlp、FFmpeg/ffprobe、Playwright、Chromium、SQLite schema 版本；目标安装流程清晰、自动检测工具，yt-dlp 可独立升级并跑 smoke tests。站点特殊处理后续收敛到 site_adapters。

### 里程碑与验收

- V0.1：单 URL → 真实 metadata → 真实格式 → 选择 → DownloadTask → 真下载 → 必要合并 → ffprobe；不做播放列表、浏览器嗅探、登录或 UI 美化，先稳定 Core，再 Tests/API/UI。
- V0.2：播放列表、队列、SQLite、重试/取消/历史、父子任务；10 条中制造 1 条失败，其他继续，汇总 9 成功/1 失败且可单独重试。
- V0.3：Playwright/Chromium/CDP 嗅探与结果 UI；真实 JS 页面可识别至少一种媒体且不误判图片/CSS/JS。
- V0.4：请求上下文复用；自有/获授权测试资源在浏览器可访问，合法当前上下文可供下载器成功保存。
- V0.5：完整 HLS/DASH manifest 分析、音视频格式信息和 DRM Detection；V0.6：Profile 管理、登录持久化和隔离；V0.7：崩溃恢复、续传、磁盘检查、token 过期、日志查看和升级兼容性。
- V1.0：易安装、依赖自动检测、重启恢复未完成任务、可读错误、日志无敏感泄漏、稳定基本 UI 与关键测试。
- Future Ideas 放到 V1.0 稳定以后：浏览器扩展、拖拽/剪贴板/右键发送、命名模板、字幕/封面嵌入、metadata、限速、定时、更多站点、原生 macOS/菜单栏；前期 metadata 可展示字幕，不据此扩大首版字幕处理范围。
- COMPLETED 必须：最终文件存在且非空、ffprobe 可读、至少一个有效媒体流、存在预期视频/音频、后处理退出正常、临时文件清理或登记；父列表按子任务汇总。
- Unit 覆盖路由/文件名/识别/HLS/DASH/DRM/状态/错误；Integration 真实调用 yt-dlp/FFmpeg/SQLite/Playwright；E2E 分阶段覆盖单视频、列表、取消、单项失败、重启、MP4/HLS 嗅探、DRM 停止、磁盘不足和 FFmpeg 失败。
- 自动测试使用自有、获准或开源测试媒体；不依赖付费账号，付费平台仅手工兼容性测试。真实下载验收不能用 sleep、静态 JSON、空文件或假进度替代。

### 开发协作与待调查事项

- 重要修改前读 README、路线原件、当前源码/测试；尽量一次只改一层，新增核心功能要测试。不确定第三方 API 时查询当前官方资料，重大架构改变先解释和更新基线。
- 每轮汇报修改/原因/涉及文件/方法/结果/已知问题，区分结构检查、实际运行、UI 和媒体有效性证据。
- 原件偏向 macOS，但首版最低系统版本/架构、Python 与依赖版本、默认下载路径和公开测试媒体尚待子项目只读调查；“内置浏览器”展示方式与 Web UI 的关系需要后续澄清。
- 当前仅创建资料与工作流，未安装依赖、执行产品代码、下载媒体或验证站点兼容性。需求已有输入不应重复询问；从附件基线继续细化技术方案，再形成执行 PLAN。

以上是初始输入；Agent 将其整理到各节，保留约束和取舍，不把尚未核实的技术假设当事实。实现方案见 `docs/技术方案.md`。

## 1. 项目目标与使用场景

本机 Mac、自用、简单 Web UI，保留单视频下载闭环，增加播放列表和日常任务管理。用户已同意准备 V0.2；本版本与任务 PLAN 联合封存后申请实施批准。

## 2. 交付物与优先级

V0.1 已完成。V0.2 交付可编辑源码、播放列表预览与勾选、独立任务队列、有限自动重试和取消、SQLite 历史、音轨语言选择、自动公网 DNS 适配、定向测试和实际浏览器验收。无浏览器嗅探、登录、断点续传、转码、字幕下载或公开服务。

## 3. 现有资产与补充资料

V0.1 已合流私有仓库，当前基线 91b48235c9799d86a704a726017b5c4897461252。已有真实解析/下载、HTTP/HLS/DASH、FFmpeg/ffprobe、Web UI 和安全检查。原始路线继续仅本地留存。用户提供 YouTube 视频 7K1sB05pE0A 用于兼容性验证；已解析 metadata 和读取媒体范围，尚未完成该视频全量下载验收。

## 4. 功能、流程与接口

列表仅预览 metadata；用户勾选后每条成为独立任务。默认同时下载 2 条，可配置 1–3；失败不阻塞其他条目。格式按各视频真实候选独立确定；提供分辨率上限、音轨语言/原始音轨标识，无法可靠确定时要求选择。单视频继续可手动选择格式。

支持排队与活动任务取消、失败项重试、父列表汇总和分页历史。重启保留记录，将未完成任务标成中断，用户重试从头下载；不承诺续传。成功文件不覆盖、不因取消删除。

## 5. 目标环境与技术约束

仍以本机 macOS arm64、Python 3.12 项目 .venv、已装 FFmpeg/ffprobe 为验收环境。采用标准库 SQLite 和独立任务进程。默认输出 downloads/，数据库等运行数据存 runtime/，均忽略 Git。

自动 DNS 模式先使用系统解析；失败或得到非公网结果时，可向固定 Cloudflare HTTPS DNS 查询目标主机名，只接受公网结果并校验 TLS。保留 system 模式和手动 --resolve；不修改系统网络配置或关闭安全检查。该模式会向 DNS 服务商发送主机名，不发送完整视频 URL、Cookie 或本地文件。

## 6. 边界、安全与非目标

仅监听 127.0.0.1，保留 session token、Host/Origin/CSRF 校验。私有 GitHub 仅保存代码、测试和脱敏记录；不上传数据库、媒体、Cookie、签名 CDN URL、原始资料或登录态。不付费、不公开部署、不绕过 DRM/认证，不自动读取浏览器凭据。

数据库只保存安全来源标识和任务元数据；无法安全持久化的 URL 重启后需重新输入。允许删除本任务可核实的临时文件，禁止删除已发布文件和用户原件。未来数据库迁移必须先备份。

## 7. 验收标准与证据

10 条真实本地测试媒体中注入 1 条失败，应汇总 9 成功/1 失败；修复来源后仅重试失败项。验证并发上限、排队/下载/后处理取消、取消与发布竞争、重启历史、中断任务和重复点击。最终文件须通过 ffprobe，再发布并标记完成。

公网验证包括用户给定 YouTube 视频的真实解析、原始或明确选定语言音轨及完整下载，以及公开播放列表前若干条 metadata 预览；不自动整表下载。实际浏览器操作覆盖列表勾选、队列、取消、重试与历史。网络/站点阻断单列，不把本地模拟或范围读取当公网下载成功。

## 8. 已确认决定与剩余未知项

沿用本机 Mac + 简单 Web UI，V0.2 范围为列表、任务管理、音轨和网络适配。实现细节采用技术方案 v3 和新任务 PLAN。YouTube 全量可达性、公开列表返回字段及不同语言标识在批准后实测；已有 API 与真实 metadata 证据足以进入实现，不承诺所有站点兼容。若站点要求登录或验证码，报告阻塞且不绕过。

当前 BRIEF v2 是新候选；原 V0.1 批准记录及完整字节保存在 Git 历史，本候选不追溯修改旧批准。

## 9. 最终目标补充（用户直接授权，2026-09-21）

项目文件夹内交付可双击的 Mac App，无需 Agent 或终端日常辅助。左侧切换“下载”和“格式转换”。下载输入网址、先拉取列表再勾选/一键全选，支持单视频或全列表并发队列；可选质量，显示文件名、实际格式、时长与圆形进度，原生选择保存位置。预留统一提示区：成功切换解析/网络路线时提示，安全路线都失败后给明确错误。

转换允许一次选择多个、混合格式本地文件，自动识别实际格式/时长；选择目标格式与保存位置，真实 FFmpeg 转换并验证产物。应用和转换完全本地运行、不调用智能体；网络视频解析下载仍需要网络。原文“离线”按此物理边界落实，不能宣称联网下载可断网完成。

本补充覆盖此前“不做转码/原生窗口/任意保存位置”的阶段限制；其余私有仓库、无覆盖、不上传媒体/凭据、非 DRM 绕过约束保留。用户明确授权为完成以上目标自主决定、实施和记录，不再询问计划/权限批准（工具环境强制控制仍依法遵守）。交付问题与解决记录，完成前持续推进。

## 10. 独立 App（2026-09-22）

用户要求“改造成独立app”，延续本项目先整理方案后直接执行的授权。交付内置运行环境的 Apple Silicon Mac App，可单独移动，运行不依赖项目源码、.venv、Homebrew 或 Agent。历史/设置/日志在用户 Library/Application Support/LocalMediaGrabber，默认媒体在用户 Downloads/视频下载；升级保留历史和原媒体。提供明确旧历史导入，不把私有历史嵌入 App。维持现有下载和离线转换功能，不扩大至 Intel、公开分发、付费签名/公证。验收须从项目以外位置启动，隔离开发环境，真实转换与联网解析下载。

## 11. 清空记录与音频模式（2026-09-22）

用户明确要求“下载记录必须支持清空”“选择下载视频/仅下载音频”，并授权“请添加功能，免批准”。清空当前功能页已结束任务，保留正在处理的任务和媒体文件；按用户后续要求，不提供恢复功能，清空后不可恢复记录；已下载媒体不删除。单视频及播放列表支持视频/仅音频模式：音频优先选独立音轨，无独立音轨时提取到M4A并明确提示；无音轨报错。保留独立App交付、重启持久化和安全网络规则。

## 12. V0.4 网页嗅探（2026-09-22）

用户要求“那就开始做吧，v0.4”，延续此前先整理方案后直接实施、无需批准授权。交付随独立App打包的专用浏览器窗口、网页播放与媒体发现、候选解析/质量选择、视频或仅音频下载。上下文仅本次会话使用，不读取已有浏览器登录态；不绕过DRM，不处理直播，不持久化登录凭据。原路线V0.3嗅探与V0.4上下文复用合并为本版本，独立App此前版本号与原路线不再混用。

## 13. 嗅探独立浏览器功能页

用户要求嗅探与下载/格式转换并列于左栏，点开可直接浏览网页，自行登录并打开目标内容后分析捕获视频/音频。切换功能保留本次会话；延续免批准实施，正常登录由用户完成，不绕过网站限制。
