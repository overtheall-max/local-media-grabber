# 视频下载 · Local Media Grabber V0.1

本机 Mac 上的单视频解析与保存工具。使用 yt-dlp 获取真实格式，下载到独立临时目录，必要时通过 FFmpeg 无转码合并，ffprobe 检查预期媒体流，最后安全保存。已有文件不会被覆盖。

## 安装与启动

本次目标环境：macOS 27.0 / Apple Silicon、Python 3.12、FFmpeg/ffprobe 8.1.1。其他系统未验收。

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip --isolated install --cert /etc/ssl/cert.pem --index-url https://pypi.org/simple -r requirements.lock
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
.venv/bin/media-grabber
```

启动前确保 `ffmpeg`、`ffprobe` 在 PATH 中。本机已安装；项目不自动下载或升级系统二进制。依赖和传递依赖固定在 `requirements.lock`；运行时使用系统 CA，TLS 校验开启。

应用自动打开浏览器，仅监听 `127.0.0.1:8765`。会话随机凭据由启动入口交给页面，地址片段立即清除，不写访问日志或持久存储。直接输入裸地址或刷新页面不会恢复凭据；重新启动工具可重新打开。退出使用终端 Ctrl+C；请先等待活动下载完成，首版无暂停/取消/重启恢复。

默认保存到启动目录的 `downloads/`；建议从项目根目录启动。可指定路径或端口：

```bash
.venv/bin/media-grabber --output "$HOME/Downloads/LocalMediaGrabber" --port 8766
```

路径由启动方指定，网页不接受任意文件路径。下载、运行记录、虚拟环境和用户原始资料均被 Git 忽略。

## 使用

1. 输入公开单视频 HTTP(S) URL，点击“分析”。
2. 从真实格式中选择音视频合一、纯视频或纯音频。纯视频可选择一个附加音轨；两路下载会无转码合并为 MKV；HLS 下载也会无转码封装为 MKV，避免将 TS 内容误命名为 MP4。
3. 点击下载，查看“下载 → 后处理/合并 → 校验与保存”状态和实际字节进度。
4. 完成后页面显示本机文件路径、有效媒体流、时长和临时文件清理结果。失败显示阶段和错误代码，不显示原始异常或令牌。

未知总大小不伪造百分比。校验流类型、编码有效性、非空文件与时长；ffprobe 结构检查不等于全片无损证明。无音轨的公开样本不据此声称音视频均已验证。

## V0.1 边界

- 一个活动解析或下载；其余请求明确提示忙，最多保留 100 个会话任务。
- 无播放列表、登录、浏览器嗅探、字幕下载、持久历史、暂停取消、直播或自动转码。
- 只走受控 HTTP(S) 下载、普通无加密 HLS、原生 DASH 分片。需要其他协议或不安全外部下载回退时明确拒绝。DRM 明确阻断；无 DRM 提示时仍标记 UNKNOWN。
- 默认不使用环境代理。每次连接检查所有 DNS 地址并直接连接已验证 IP，重定向与分片也走同一边界；拒绝本地、私网、保留地址和 URL 内凭证。FFmpeg 仅处理本地文件。
- **Fake-IP 网络**：如果代理把公网域名解析到 `198.18.0.0/15` 等保留地址，程序会拒绝。请让目标域名返回真实公网 IP，或在启动时使用 `--resolve 域名=已核实公网IP[,公网IP]`。该选项只对精确域名固定真实公网地址，HTTPS 继续校验原域名；不会修改系统 DNS，也不能指定私网或保留地址。地址需从可信 DNS 来源查询，可能随时间变化，不内置网站 IP。
- 测试用 Python harness 只允许指定本地 fixture origin；正式 CLI/API 不提供私网放行开关。
- Python worker 并非操作系统级沙箱；站点解析器本身是受信依赖。升级 yt-dlp 后必须运行网络边界和真实下载回归，不能把“包升级成功”当作功能正常。

临时产物在输出目录 `.work/<task_id>/`；失败时保留并在任务中登记，重启不会自动恢复或删除。成功以同一文件系统的拒绝覆盖发布操作保存，重名加数字后缀。

## 验证

```bash
.venv/bin/python -m pytest -q
RUN_PUBLIC=1 .venv/bin/python -m pytest -q tests/test_public.py
.venv/bin/python tests/serve_acceptance.py
```

默认测试含 FFmpeg 真实生成媒体、HTTP 传输、yt-dlp 下载、HLS、DASH 分离流合并、ffprobe 和失败路径，需可绑定本地端口。公开媒体测试需显式开启；下载 Test Videos 提供的 1 MB Big Buck Bunny 样本，仅本地使用。手工界面 harness 会打开带随机会话凭据的本地页面，并在终端打印可填入的 fixture URL，退出后临时 fixture 自动清理，最终产物保留。

[公开样本出处](https://test-videos.co.uk/bigbuckbunny/mp4-h264)。公开样本媒体不上传 Git。本机曾因 Fake-IP 拒绝公开样本；使用经 HTTPS DNS 查询核实的公网地址，通过启动参数完成了公开样本下载。可用 `TEST_PUBLIC_RESOLVE="域名=公网IP"` 给公开测试提供相同的显式地址。该结果不代表所有网站兼容，详见任务证据。

## 项目记录

- [需求与验收](.project/BRIEF.md)
- [技术方案](docs/技术方案.md)
- [当前状态](.project/CURRENT.txt)
- [本次执行计划](.project/tasks/T-20260921-001-v01/PLAN.md)
- [本次验证证据](.project/tasks/T-20260921-001-v01/EVIDENCE.md)

恢复入口：读取 `AGENTS.md` 并继续当前任务。计划和 BRIEF 批准后保持不可变。
