# V0.2 最终验收证据

日期：2026-09-21 至 2026-09-22。目标环境：本机 macOS 27 / arm64；Python 3.12.9；FFmpeg/ffprobe 8.1.1；yt-dlp 2026.8.19。用户最终目标包含原生 App、下载/播放列表、格式转换；直接执行授权见 PLAN 第 9 节。没有伪造用户哈希回复。

## 自动验证

- 旧版受影响回归：25 passed，公网测试未自动运行。
- 扩展后的全套本机回归：41 passed，1 deselected；包含真实 HTTP/HLS/DASH、格式/语言、安全校验、10 条列表失败隔离、9 种转换目标、取消、重启/提交恢复。
- 后续新增数据库独占/未知 schema、输出目录失效、CNAME/TTL 边界后，运行受影响 tests/test_v02.py + tests/test_api.py：22 passed；与上一组重叠，不相加。当前总计 44 个非公网测试。
- 最终选中格式持久化与取消清理调整，定向重跑活动取消、重启/发布恢复和三种真实下载：5 passed；未因普通提交/push 重跑全套。
- Node --check 前端脚本、Python compileall、Swift 原生 App 构建及本地 codesign 成功。两条依赖弃用告警为 Starlette/httpx 和 AnyIO 别名，不影响测试通过；未为消除告警引入新依赖。
- 初次测试在工具沙箱遇 socket.bind PermissionError；在授权的本机端口权限下重跑通过，未将环境阻断算产品成功。

## 公网与真实产物

用户 URL：https://youtu.be/7K1sB05pE0A 。规范来源为公开 MIT 单变量微积分第一讲。

- 自动 DNS 生产代码解析页面及媒体 CDN；格式 135（480p）+ 140-10（en-US，original），第一次真实全量尝试遇临时网络失败后自动重试成功。
- 产物：163756825 bytes，Matroska，3092.34 秒，音频+视频均有效。此为全量下载、合并、probe 与无覆盖发布，非范围探测。
- 原生 App 内从公开列表勾选第一条再次完整下载，task 324db6172a164d88a071918891f6ed7b，attempt 1，COMPLETED；同样 163756825 bytes / 3092.34 秒 / audio+video。
- App 产物 SHA-256：404e3be7b6926abe59b5a4e7e8b5fb1ca1baece781f56cda2efcc8098b928e37。
- 完整播放列表 metadata：https://www.youtube.com/playlist?list=PL590CCC2BC5AF3BC1 ，原生 App 读到 35 条、标题与时长。全选显示 35，取消全选变 0，单独勾选第一条变 1。未整表下载 35 条长视频。
- EJS 分支未触发、没有安装额外 JS challenge 依赖；不把该视频成功扩展为全站兼容保证。
- 本机产物及完整脱敏校验清单：runtime/acceptance/final-manifest.json（Git 忽略）。原始响应、媒体、数据库均未上传。

## 原生 App 实际操作

通过 CUA 原生窗口交互和截图检查，未用静态 mock 或源码检查代替 UI：

1. 双击/启动项目 视频下载.app，原生 WKWebView 显示左侧“视频下载/格式转换”、链接输入、保存位置、任务及提示区。
2. 首次正常选择项目目录后成功启动；存储安全作用域书签后再退出/重开，无需再次选择项目，使用新的随机 loopback 端口且历史完整恢复。
3. 原生多文件选择器同时选择 MKV/MOV/MP4 三个真实样本，自动显示真实容器、00:04 时长、文件名；原生目录选择器指定 downloads/验收输出。
4. 三文件批量转换为 MP4 全部 COMPLETED，产物分别 203579/204070/203579 bytes，有效音视频；同名自动编号，输入文件保留。
5. 实际长视频转换进度达到 13%/28%；从界面取消后 CANCELLED；点击重试再次进入转换，4% 时取消，原文件完整、无最终半文件。任务 d99d908354af415ebaf79e4133cdb544，最终 attempt 2 CANCELLED，是验收主动停止，并非未完成的用户交付任务。
6. 原生下载任务截图显示实际圆环 31%、44%、90%，480p、MKV、时长及“系统解析不可用，已切换公网 DNS 路线”。完成后圆环为勾号，显示最终路径。
7. file:///invalid-video 输入显示“仅支持无账号密码的 HTTP(S) URL”，未访问本地来源，统一提示区可见。
8. 列表与转换历史在退出/重开后仍在。最终媒体任务不自动重下；没有 Agent 参与运行路径。

## 证据边界

本机 App 已实测；未验收其他 Mac/Windows，也未制作全平台自包含安装器。Swift App 依赖本项目 .venv、源码和这台 Mac 已安装的 Python/FFmpeg。离线转换禁用网络协议；网络下载当然仍需联网。独立输出目录实测通过，没有第二块物理磁盘的跨卷现场测试。ffprobe 结构/时长检查不声称全片感知无损；未承诺登录、嗅探、直播、DRM 或所有站点。

自动化测试、真实公网、实际 App 交互和 Git 合流分别记载。Git 的最终 PR/merge 事实在实际发生后写入状态和 RUNLOG。

最终候选复核：稳定任务节点版本的 App 已退出后重开，原生下载页及 35 条列表、完成历史、路线提示正常显示；codesign --verify --deep --strict 与 git diff --check 通过。独立诊断服务已停止，交付 App 保持可用。
