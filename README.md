# 视频下载 · Local Media Grabber V0.4

本机 Mac App：下载单个视频或播放列表，批量转换本地视频/音频。文件和历史都留在本机，日常操作不依赖 Agent。

## 打开 App

双击 **视频下载.app**，也可以把它单独拖到“应用程序”、桌面或其他目录。运行时无需项目文件夹、Python、Homebrew、FFmpeg 安装或 Agent；App 内已包含运行环境和媒体工具。

本次成品为 **Apple Silicon（M 系列）/ macOS 26 及以上**，约 588 MB（含专用浏览器）。最低系统要求来自实际内置二进制依赖，不能在 Intel Mac 使用。已在本机 macOS 27 实际验收，未声称其他 Mac 实机验证。当前为本地 ad-hoc 签名，未办理 Developer ID 公证，跨电脑分发的系统信任体验不在本次交付内。

默认媒体保存到 `~/Downloads/视频下载`，可在界面改选；下载/转换保存位置分别记住。历史、设置、日志位于 `~/Library/Application Support/LocalMediaGrabber/`，与 App 所在位置无关。退出 App 会停止自己的处理任务，中断记录可重试。移动 App 前先退出，移动后再打开。

**旧版升级**：菜单“视频下载 → 导入旧版历史…”选择旧项目 `runtime/tasks.sqlite3`。导入前停止服务，检查版本和完整性，保留独立备份；当前已经有历史时拒绝覆盖。旧数据库与已下载媒体保持原位置，不自动搬动媒体。菜单“打开应用数据位置”可查看数据目录。本机此次已完成旧历史导入，无需重复导入。

## 视频下载

1. 左侧选“视频下载”，粘贴网址，点“拉取内容”。含播放列表标识的网址自动进入列表；也可手动选“单个视频 / 播放列表”。
2. “下载内容”可选“下载视频 / 仅下载音频”，对单视频和播放列表都有效。仅音频优先下载独立音轨、保留原格式；合一视频来源或 HLS 会提取为 M4A（AAC 192 kbps），最终文件不含视频。无音轨明确报错，列表其他项继续处理。
3. 单视频显示真实画质、容器和音轨。纯视频需要附加音轨才有声音；优先预选明确标记的原始音轨，仍可手选。
4. 播放列表先显示标题与时长，勾选需要的条目或“全选已加载”。长列表可“拉取完整列表”，最多单批 1000 条；首次 50 条、后续每批 200 条。不会因拉取而自动下载。精确格式在每条视频解析后显示，不用虚构格式填表。
5. 选择画质上限和音轨偏好，通过“选择文件夹”设置保存位置，再下载选中项。按真实可用画质选择，不放大低清源；音轨无法确定时该条进入待选，其余继续。
6. 默认并发 2 条，其他自动排队。每条显示小圆环、阶段和进度；大小未知时显示不确定状态，通过合并、媒体校验和保存后才标完成。
7. 可以取消、重试或仅重试列表中的失败项。完成后“打开位置”定位文件。同名文件自动加序号，永不覆盖旧文件。

“清空已结束记录”移除当前页已完成、失败或取消等已结束任务的历史，进行中的任务保留；不删除媒体文件。清空后不提供恢复功能，重开 App 也不会重新出现。

视频模式下，分离音视频/HLS 下载保存为 MKV，采用无转码合并/重新封装。需要 MP4 等其他容器可转到格式转换页处理。

## 网页嗅探

1. 输入目标网页网址，点击“打开网页嗅探”。App 会打开随包提供的专用 Chromium 窗口；无需另装 Chrome。
2. 在网页窗口正常播放视频/音频，再回到主窗口查看候选。可以手动登录网站，但不读取现有浏览器的登录态，不保存长期登录 Profile。
3. 点击候选的“解析并选择”，选择真实可用格式与“下载视频 / 仅下载音频”，使用既有保存位置和队列下载。未知时长/画质会明确待解析，下载后显示实测时长；不把部分试听当完整歌曲。
4. “停止嗅探”关闭网页窗口并清除候选；已加入的任务保留内存中的必要请求信息并继续处理。退出 App 后上下文失效，失败任务需要重新嗅探，不能靠旧历史恢复登录。

支持常见 HTTP 视频/音频、普通 HLS 和 DASH。只发现网页实际请求过的资源，不会凭空获得网站未提供的质量。最多保留 100 个去重候选；图片、脚本和独立分片不作为完整媒体列出。保护标记阻断，暂不支持加密 HLS、直播、Service Worker 专用播放和 WebSocket 媒体拼接。网页本身限制登录/地区/VIP 时正常提示，不绕过认证或 DRM。

浏览器经应用内认证代理使用既有公网连接规则，HTTPS 不解密、证书照常验证。Cookie/Authorization/带令牌的媒体 URL 仅在运行内存及 worker 私有管道中流转，不写历史和日志。签名 URL 不直接展示在候选表中。

## 格式转换（可完全离线）

1. 左侧选“格式转换”，点“添加文件”，可多选不同格式；也可以按每行一个输入完整本地路径。
2. 自动探测实际容器和时长。统一设置目标格式，也可为表格中的每个文件单独选择。
3. 选择保存文件夹，点“开始批量转换”。原文件保持不变，输出仍须通过媒体校验。

支持的目标：MP4、MKV、MOV、AVI、WebM、MP3、M4A、WAV、FLAC。MP4/MOV 使用 H.264/AAC，WebM 使用 VP9/Opus，AVI 使用 MPEG-4/MP3；MKV 优先无损重新封装。音频格式会提取音轨。重新编码可能改变画质；缺少必要音/视频流会明确报错。转换仅允许读取本地文件协议，不联网，也不调用模型。

## 提示、网络与记录

“提示与问题”区显示错误以及成功切换路线的提示。系统 DNS 失效或返回 Fake-IP 时，默认向固定 Cloudflare HTTPS DNS 查询目标主机名，不发送完整视频 URL 或凭据；仍拒绝私网/保留 IP，并验证 TLS。主解析失败时可尝试受同一网络规则约束的通用提取；不通过切换路线绕过 DRM、认证或验证码。

网络暂时失败最多自动重试 3 次，间隔 1/2/4 秒；每次重新取得来源信息。401/403、DRM、磁盘不足等不盲目重试。**离线指 App 和本地转换可独立工作，网络视频解析/下载仍需要联网。**

独立 App 历史位于 `~/Library/Application Support/LocalMediaGrabber/tasks.sqlite3`（备用 CLI 默认仍为 `runtime/tasks.sqlite3`），转换输入路径和任务元数据仅保存在本机；不保存原始解析响应、Cookie 或签名媒体 URL。无法安全保存的来源在重启后需要重新输入。未完成任务在重开后标“已中断”，不自动发起下载，也不支持断点续传。失败的临时文件记录在任务中，取消会清理自己的当前临时文件，已完成媒体不删除。

当前不含持久登录、直播、字幕处理；不保证所有网站永久兼容。不修改系统 DNS/代理，不读取已有浏览器登录态。

## 维护与重建

成品日常使用无需重建。仅开发者从源码重新打包时需要 Swift、Python 3.12 和 FFmpeg 构建工具：

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip --isolated install --cert /etc/ssl/cert.pem --index-url https://pypi.org/simple -r requirements.lock
.venv/bin/python -m pip install --no-index --no-deps --no-build-isolation -e .
PLAYWRIGHT_BROWSERS_PATH="$PWD/runtime/browsers" .venv/bin/python -m playwright install chromium --no-shell
.venv/bin/python scripts/build_app.py
```

构建脚本递归收集非系统动态库、提取 arm64、改成包内相对加载、验证依赖闭包、逐个签名，成功后才替换生成 App。上游许可证、工具构建来源和 SHA-256 清单位于 App 的 `Contents/Resources/Licenses/`、`build-manifest.json`。成品不打包用户数据库、媒体、缓存或凭据。运行只依赖 macOS 自带系统组件。

可复跑的搬移/隔离验收（需允许本机测试和公网短视频下载）：

```bash
.venv/bin/python scripts/verify_standalone.py --app 视频下载.app
```

它将 App 复制到项目外含中文/空格路径，用额外沙箱拒绝读取项目、Homebrew 和外部 Python，运行 9 种真实转换、公开短视频完整下载以及历史重开。完整结果留在输出的临时验收目录，不上传 Git。

备用浏览器入口：

```bash
.venv/bin/media-grabber --port 8765 --dns-mode auto --concurrency 2
```

也支持 `--dns-mode system` 关闭 HTTPS DNS 回退、`--resolve HOST=公网IP` 精确指定已核实地址、`--database 路径` 和 `--output 路径`。浏览器模式可手填本地文件/目录路径，原生 App 提供系统选择器。会话 token 不写日志，页面刷新在当前会话内保留凭据；重启产生新凭据。

## 验证与交付记录

```bash
.venv/bin/pytest -q -m 'not public'
RUN_PUBLIC=1 .venv/bin/pytest -q tests/test_public.py
```

测试包含真实 FFmpeg 小样本、HTTP/HLS/DASH、列表 9 成功/1 失败与单项重试、9 种转换目标、取消进程组、SQLite 重启/发布对账和网络边界。默认测试需要绑定本机端口。公网、实际 App 界面和自动测试证据分别记录；不把源码、模拟或范围请求当完整下载。

- [问题与解决记录](docs/问题与解决记录.md)
- [本任务验收证据](.project/tasks/T-20260921-002-v02/EVIDENCE.md)
- [需求](.project/BRIEF.md) · [技术方案](docs/技术方案.md) · [当前状态](.project/CURRENT.txt)
- [执行计划与用户直接执行授权](.project/tasks/T-20260921-002-v02/PLAN.md)

独立打包证据：[任务验收记录](.project/tasks/T-20260922-001-standalone/EVIDENCE.md)。

V0.3.1 清空与仅音频验收：[任务记录](.project/tasks/T-20260922-002-history-audio/EVIDENCE.md)。

V0.4：[网页嗅探方案](docs/技术方案/V0.4-网页嗅探.md) · [验收证据](.project/tasks/T-20260922-003-sniffer/EVIDENCE.md)。独立浏览器搬移验收：`.venv/bin/python scripts/verify_sniffer_bundle.py`。
