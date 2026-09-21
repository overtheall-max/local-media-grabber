# 视频下载 项目需求确认

BRIEF_VERSION=v1
PROJECT_ID=local-media-grabber
CREATED_AT=2026-09-21T20:52:48+08:00
LAST_UPDATED=2026-09-21T20:58:08+08:00

本文件保存整个项目长期有效的需求、约束和已确认决定。子 Agent 应先调查能够从文件、环境和资料中查明的事实，再把真正需要用户选择的问题按依赖分批提出；只在这里保留归纳后的结论，不复制聊天全文。

## 用户已提供的需求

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

用户本人本地使用，最多分享给熟悉朋友。以输入 URL、辨识能否解析、选择真实格式、保存并核验文件为成功路径。长期包括浏览器嗅探兜底，范围按原件阶段递进。

## 2. 交付物与优先级

当前规划 V0.1：可编辑 Python 源码、可重复安装说明、真实格式选择与单视频下载、必要合并、ffprobe 校验、定向测试及证据。列表/SQLite/历史/取消在 V0.2，浏览器嗅探及登录在后续阶段。

用户已明确选择：本机 Mac + 简单 Web UI。交付以本机 macOS 27.0 arm64 验收，其他系统兼容不属于 V0.1。

## 3. 现有资产与补充资料

完整 2182 行路线原件已在本任务读完，SHA-256 与上文一致。当前仓库只有项目入口、规则、需求、方案和本地资料，没有产品源码。原件继续仅本地保存，不修改、不上传。

## 4. 功能、流程与接口

按原件 V0.1 实现：单 URL → 真实 metadata/formats → 用户选择 → DownloadTask → 下载 → 后处理 → ffprobe → 最终文件。展示真实音视频属性，不用静态数据或模拟进度。首版不包含播放列表、嗅探、登录、字幕下载及界面美化。格式方案与接口见技术方案第 7 节，当前为待审查建议。

## 5. 目标环境与技术约束

本机只读核实：macOS 27.0 / arm64，Python 3.12.9 可用，FFmpeg/ffprobe 8.1.1 可用。建议使用项目独立 .venv，不改变系统或 Anaconda 环境；所选 Python 3.12 尚未安装 yt-dlp/FastAPI/Uvicorn/Playwright。首版不需要安装嗅探用 Chromium。兼容范围限定本机 Mac，不把本机结果扩展到其他系统。

建议默认输出项目 downloads/，启动参数可指定输出根目录；运行数据不上传 Git。输出位置由服务端确定，浏览器请求不接受任意保存路径；不覆盖已有文件。

## 6. 边界、安全与非目标

保留上述来源、安全和隐私约束：私有 GitHub 只保存代码、测试与脱敏文档；媒体、Cookie、Profile、完整响应、原始资料不上传。无付费、无公开部署、无 DRM 绕过，不使用或导出浏览器现有登录态。工具安装、真实测试媒体和修改路径须列入后续批准计划。

## 7. 验收标准与证据

V0.1 必须真实解析并下载至少一个允许下载的公开测试视频；可控真实媒体补充验证分离音视频合并及失败路径。真实格式可选择，后处理成功，产物非空且 ffprobe 识别到预期流，最终发布成功后才 COMPLETED。失败有明确阶段和错误。若包含 Web UI，必须实际操作并保留界面检查结果。结构检查、媒体检查、外部站点兼容性和 UI 证据分别记录。

## 8. 已确认决定与剩余未知项

附件给定的架构、阶段、隐私和严格完成判据继续有效，不重复询问。首版交付载体与平台已确认。公开测试使用 Test Videos 明确提供下载的 Big Buck Bunny MP4 小样本（https://test-videos.co.uk/bigbuckbunny/mp4-h264），不重新分发；实际可达性和下载正确性在批准后验证。浏览器嵌入方式、Profile 与完整 DRM/manifest 分析只阻塞后续对应阶段。

本文与 PLAN 将联合封存；当前未批准。用户需求回答用于更新本文；不会被当作产品实施授权。
