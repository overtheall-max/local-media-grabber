# 独立 App 验收

2026-09-22，Apple Silicon，当前 macOS27。

- 包约93MB，内置 Python3.12.9、固定应用依赖、FFmpeg/ffprobe8.1.1。100个 Mach-O 的非系统依赖全部包内相对引用；系统最低要求26.0；codesign --verify --deep --strict 通过。
- 迁移/设置/API定向测试10passed，两条原有依赖弃用警告，无失败。
- 实际复制到 `/private/tmp/独立 App 验收 6jg24h3x/移动后的 视频下载.app`。sandbox-exec明确拒绝读取项目根、/opt/homebrew、/Library/Frameworks/Python.framework；代码主动尝试读取三者均 PermissionError。
- 该隔离条件下，包内 FFmpeg生成2秒音视频；包内 Manager/worker转换 MP4/MKV/MOV/AVI/WebM/MP3/M4A/WAV/FLAC，9项均 COMPLETED。公网 test-videos.co.uk Big_Buck_Bunny_1080_10s_1MB.mp4 完整下载通过，probe与发布成功；重开历史10项完成。详细媒体/probe证据保存在该临时目录 result.json。
- 原生 CUA从同一项目外路径启动，直接进入界面，无旧项目目录授权步骤。默认输出为用户Downloads/视频下载。
- 原生菜单“导入旧版历史”选择旧 runtime/tasks.sqlite3，提示成功；旧35条播放列表与5项任务恢复。源文件保持原地；导入独立备份与工作库inode不同，后续新任务仅新增工作库。
- 从独立原生界面输入项目外sample.mp4，识别2秒音视频，实际转换为用户Downloads/视频下载/sample.mp4并显示完成。
- 初次动态闭包探针遇自引用installID，初次Python bin启动器探针找不到Framework资源；均修复后重建并真实验证。首轮隔离验收脚本少传output参数，修正后完整验收通过。

没有删除/重命名宿主Python或Homebrew，没有把开发者环境成功当独立成功；拒绝读取由额外沙箱强制。未在Intel/其他Mac实测，未做Developer ID公证。此次无需重下载上轮163MB YouTube长片：核心未修改，独立包以新的公网短片全量确认网络/SSL/下载/工具路径。

最终 V0.3 成品重开：原生窗口显示 V0.3，恢复旧35条列表和历史，默认输出为用户 Downloads。源代码、包内 Python 和 UI 文件一致；启动后签名仍通过，未写入 App 包。
