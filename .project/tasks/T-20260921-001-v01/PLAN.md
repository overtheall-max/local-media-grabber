# T-20260921-001-v01 V0.1 单视频闭环

PLAN_VERSION=v1
PLAN_STATE=DRAFT
CREATED_AT=2026-09-21T20:55:59+08:00
BASE_BRANCH=main
BASE_COMMIT=fc82afc047e99d087c1a95757d519163f1e8c0c9
PROJECT_BRIEF=.project/BRIEF.md
BRIEF_VERSION=v1

## 1. 目标

从既有路线完成需求与技术方案，规划并在精确批准后实现单视频解析、格式选择、下载及媒体验证闭环

## 2. 范围与边界

交付本机 macOS 27.0 arm64 的 V0.1 本地 Web 工具：单 URL 真实解析、真实格式与音轨选择、下载、必要无转码合并、ffprobe 验证、拒绝覆盖保存。当前会话任务可查看；不做列表、持久历史、暂停取消、登录、嗅探、原生 GUI、直播、自动转码或跨平台承诺。

允许修改：pyproject.toml、requirements.lock、.gitignore、README.md、src/media_grabber/ 下本次功能源码与静态前端、tests/ 下本次单元/集成测试和小型文本 fixtures、docs/技术方案.md，以及当前任务与项目控制记录。只创建有用途文件，不预建未来模块。

批准后允许：使用现有 Python 3.12 建项目 .venv；从官方 PyPI 安装并锁定 yt-dlp、FastAPI、Uvicorn 及其传递依赖，测试依赖 pytest/httpx 与打包依赖 setuptools；复用现有 FFmpeg/ffprobe，不升级系统/Homebrew，不安装 Chromium/Playwright 或额外 JS runtime。允许项目内 runtime/、downloads/、.venv/ 和测试临时目录写入，全部忽略 Git；启动仅 127.0.0.1 的服务及 fixture 服务，用受控浏览器实际检查 UI。

允许下载 Test Videos 页面 https://test-videos.co.uk/bigbuckbunny/mp4-h264 明确提供的 1 MB Big Buck Bunny 样本，仅本地测试；允许用 FFmpeg 自生成短媒体、经本地 HTTP 真实下载并合并。媒体不上传。允许现有私有 GitHub 的任务分支、Draft PR、核验后合流和 closeout，不公开发布、不付费、不使用账号凭证。

## 3. 已确认事实与未知项

基线 main=fc82afc047e99d087c1a95757d519163f1e8c0c9。初始工作树干净，无产品源码；原件 2182 行已完整读取，SHA-256 与 BRIEF 一致。现有 Python 3.12.9、FFmpeg/ffprobe 8.1.1；Python 3.12 未安装上述应用依赖。用户明确选择本机 Mac + 简单 Web UI。

已查询 yt-dlp Python API、FFprobe JSON/stream 参数、FastAPI 同步异步边界。包安装兼容性、站点可达性、真实格式/合并和 UI 尚未验证；均为以下步骤必须验证的条件，失败记录为阻塞，不缩减验收或伪造成功。

## 技术方案采用与分工

采用技术方案 v2：D-01 用 yt-dlp Python API、metadata download=False；仅公开 HTTP(S)，拒绝列表和直播。D-03 使用原样保存或 stream copy，不自动转码。D-04 统一 Task Manager、内存任务与一个活动下载；不引入 SQLite。D-05 FastAPI/Uvicorn + 原生 HTML/CSS/JS，本机绑定 127.0.0.1，约 1 秒轮询；UI 不直接调用引擎。D-07 保留 DRM 四态，确认保护后阻断，未知不得称无 DRM。D-08 真实工具与公开媒体加可控媒体分别验收。D-09 校验同文件系统工作目录中的产物后，以拒绝覆盖操作发布最终文件。

模型字段采用方案第 7 节，重点约束写入本计划：MediaInfo 保存解析 ID/标题/来源/格式；Format 保留实际 ID、容器、编码、分辨率、音轨属性和体积是否估算；选择限解析白名单中的单格式或视频+音频；格式失效不替用户降级。Task 保存真实进度、预期媒体流、阶段错误、最终相对路径。API 用 POST /api/analyses、GET /api/tasks/{id}、POST /api/tasks/{id}/download，重复启动拒绝。

所有 API 鉴权；随机会话 token 可经启动 fragment 交付并立即清除，禁止 query/日志记录；Host/Origin 精确校验、写请求 CSRF、防任意 CORS、文本渲染标题。拒绝 URL 内凭证；公共目标限制须覆盖引擎重定向和派生媒体请求，本地 fixture 仅测试配置显式允许。不能落实时停止并记录，不假称安全。日志仅必要字段，清理 URL query、headers 和原始异常敏感信息。目录和标题受限，不能接受任意客户端输出路径。

Agent 独立完成实现、测试、文档、私有 PR 与收尾；用户只需本计划一次批准，日常步骤不重复确认。新增依赖类型、平台、登录等实质范围变化另修订计划。

## 4. 路线、分支与原子步骤

无独立并行分支，顺序 Core→Tests→API→UI。

1. 环境建立：批准核对后由 task-approve 创建任务分支；以现有 Python 建 .venv，安装列明依赖、锁定实际版本，检测 FFmpeg/ffprobe。产物为依赖配置及版本清单；安装或 API 能力失败先在本范围内排查，不修改系统环境。
2. Core：实现 URL/模型/格式白名单、统一状态、yt-dlp worker 与真实 hooks、错误分类/脱敏、目录隔离、FFmpeg 与 ffprobe 验证。状态正常路径 CREATED→RESOLVING→READY→QUEUED→DOWNLOADING→POST_PROCESSING→VERIFYING→COMPLETED；无合并仍记录后处理，只有最终发布成功才能完成。阶段异常进入失败或有依据的特殊状态。
3. Core 验证：运行定向单元；FFmpeg 生成短真实媒体，HTTP 提供直链及分离音视频清单并通过真实 yt-dlp 下载，确认合并/预期流及输出冲突；公开 1 MB 样本真实解析下载。保留简洁脱敏测试证据。失败修复仅重跑影响项；公网阻断不能以本地成功替代。
4. API/UI：实现已列接口、鉴权和本地启动入口；页面输入 URL、显示标题/真实格式/音轨、选择下载、分别展示阶段/进度/错误/保存路径。展示会话任务；明确重启无历史及当前不支持功能。启动目录默认项目 downloads，可经启动参数指定；不用美化扩展范围。
5. 集成验收：受控浏览器真实操作公开或本地媒体闭环；截图检查格式与状态，下载文件 probe 证据另存。验证重复启动、无凭据/跨源调用被拒、外部文本安全渲染。补安装/启动/输出位置/限制说明。
6. 私有交付：精确暂存与 staged diff，候选提交、push、Draft PR；更新控制记录和最终 head，核对后按规则合流 main、task-close 预览后执行收口。未完成必要验收则保留明确阻塞，不宣称完成。

每一步输入为上一步有效产物，负责人均为 Agent；用户仅在新增范围或无法自行关闭的实质问题时介入。失败保留证据与可恢复工作，禁止删除原始资料或用户媒体。

## 5. 验证矩阵

- V0：规划路径、批准哈希、依赖/说明与记录一致性；不重复行为测试。
- V1：状态禁止跳过验证、白名单格式、防路径穿越/重名、错误脱敏、输入协议、DRM 阻断、错误不变成功。
- V2：真实 yt-dlp 解析下载、FFmpeg 合并、ffprobe 预期音视频；公开样本与自生成媒体证据分开。失败覆盖非零后处理、probe 无流/缺流、权限与发布冲突；API 认证/Origin/CSRF 与重定向/私网边界；实际 UI 全流程及截图。
- 不涉及远程部署、账号、硬件或数据库迁移。普通 push 不重测。失败修改后只重跑失败项和直接依赖；最终候选进行一次受影响集成检查。

ffprobe 证明容器和预期流结构，不证明全片无损或所有站点兼容。公开样本若只有视频，不声称其证明音视频合并，合并以可控双流证据承担。

## 6. Git、发布与回退

按项目 task-approve 生成 task/任务号分支（项目既定分支规则）；仅 git add -- 精确路径，检查 staging 后提交。只使用既有私有远端，Draft PR 记录最终 head 后核对并合流，合流后 closeout；不 squash/rebase/force push。不提交 .venv、媒体、runtime、令牌、原始材料或未脱敏日志。

局部修复保留用户变化；共享历史用 git revert。只清理本任务明确生成的测试临时文件，输出媒体和原件默认保留。运行失败停止本任务进程，不杀无关进程；环境回退限本项目依赖，不更改全局工具。

## 7. 完成标准

本机可按 README 安装启动 Web 工具，真实 URL 能解析/选格式/下载/必要合并；非空最终文件可被 ffprobe 读取且包含预期有效流；后处理、验证、最终保存均成功后才完成。至少一个明确供下载的公开样本实际通过，可控双流合并及失败测试通过，实际 UI 操作通过，本地 API 安全边界验证通过。

源码、锁定依赖、使用说明、脱敏证据和控制记录完整；私有 PR 合流并完成收尾。任何缺失证据明确列为未完成，不以结构检查代替运行。

## 8. 批准请求

使用 plan-seal 联合封存 BRIEF 与本 PLAN；等待用户精确批准候选后才执行。方案可继续修改，若改变本计划采用的范围/决定则升级计划重新封存。
