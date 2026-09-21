# V0.1 验证证据

状态：V0.1 必要验收已通过，进入候选合流。下面保留首次失败及其后续关闭证据。

## 环境与安装

- macOS 27.0 arm64；Python 3.12.9；FFmpeg/ffprobe 8.1.1。
- 项目 .venv 安装官方 PyPI 包；完整版本见 requirements.lock。pip check：No broken requirements found。
- 已完成 editable 安装，media-grabber 入口可运行；测试 UI 服务绑定 127.0.0.1:8765。
- 未修改全局工具、未安装浏览器嗅探组件，未处理用户账号。

## 已取得证据

- 首轮 Core 单元 9 passed；真实 Core 集成 8 passed（MP4、HLS、DASH 双流合并、重定向拒绝、缺流/假文件及失败状态）。
- API 定向 3 passed：鉴权、Host、Origin、CSRF、静态页面安全头及无任意文件暴露。
- 最终候选全套默认测试：23 passed / 1 skipped（公开测试默认显式跳过），36.85 秒。
- 实际 FFmpeg 非零退出、输出缺失预期流、发布权限失败均不能 COMPLETED。合并/校验/发布部分故障使用定向注入，非零工具和真实媒体路径另有实际调用。
- 所有自动生成测试媒体使用 FFmpeg testsrc2+sine；真实 yt-dlp 经本地 HTTP 读取，HLS 经过无转码封装、DASH 双流合并后 ffprobe 验证视频和音频。不是模拟下载。
- 补充定向派生请求测试：1 passed；允许的本地 HLS 清单内引用另一个私网 origin，下载明确 ERR_NETWORK_POLICY，未产出最终文件。
- 2 条第三方弃用警告：Starlette 对 httpx 测试客户端及 AnyIO alias 的兼容警告；本次测试仍通过。未为消除警告新增计划外依赖。

## 首次验收阻塞（以下为历史，已按后文关闭）

1. 公开样本：RUN_PUBLIC=1 pytest tests/test_public.py 失败于解析阶段；进一步只读诊断发现 test-videos.co.uk 系统 DNS 为 198.18.0.58 / ::ffff:0:c612:3a。严格网络检查拒绝非公网地址。样本 URL 为批准页面列出的 Big_Buck_Bunny_1080_10s_1MB.mp4。没有成功下载文件，不以 fixture 成功替代。
2. UI：已写简单 Web UI 并启动真实 fixture 服务；应用尝试按启动流程打开浏览器。CUA 返回 Mac locked，无法观察页面或截图。没有实际 UI/视觉通过证据。

## 首次恢复安排（已执行）

- 用户将测试域名设为真实公网 DNS 后，仅重跑公开测试并实际 UI 闭环；不重复未受影响的全套 Core。
- 用户解锁后，用当前测试服务打印的本地 split.mpd 进行界面格式选择和下载，核对页面阶段与实际产物；服务器若需重启，重新使用启动入口产生随机会话。
- 公共测试或 UI 未通过时保持 Draft PR，不合流，不 task-close。

## 候选交付

私有 Draft PR：https://github.com/overtheall-max/local-media-grabber/pull/1

实现候选：6977eeec7a8b8118cd02d403bfe0b95cf2b5561d。后续纯记录提交不重复行为测试；该早期候选保持 Draft；最终合流以 STATUS/RUNLOG 的后续记录为准。


## 继续验收结果（2026-09-21）

用户要求完成截图所列三项。Mac 已解锁，完成如下验收：

1. 网络：通过启用 TLS 校验的 Cloudflare HTTPS DNS 查询，取得测试域名当时真实公网 IP 104.21.60.65 / 172.67.192.184（TTL 300秒）。补充启动参数 --resolve，精确域名只固定到公网地址，保留原域名 TLS 校验；拒绝 198.18/私网/回环，不改系统 DNS，也不使用环境代理。地址不内置于产品。
2. 公开测试：RUN_PUBLIC=1 TEST_PUBLIC_RESOLVE='test-videos.co.uk=104.21.60.65,172.67.192.184' pytest tests/test_public.py：1 passed（3.67秒）。实际下载 1,046,987 bytes / 10秒；H.264 1920×1080，只有视频流。完整状态序列经过后处理、验证、最终发布；临时文件清理。
3. 实际 Safari 本地双流：在页面输入本地 split.mpd，选择 format 0 视频与 format 1 音频，点击下载，页面显示已完成；文件 downloads/ui-acceptance/split.mkv，H.264 + AAC / 2.021秒 / 75,971 bytes。截图观察布局与输出路径无明显遮挡。
4. 正式 CLI 实际 UI：media-grabber --port 8766 --resolve <上述域名及地址>；通过自动打开的页面输入公开样本 URL、分析、选择 mp4、下载。观察到真实下载阶段及最终已完成、10.00秒、临时文件已清理；产物再次独立 ffprobe 通过。
5. 新增参数定向回归：非集成 Core 12 passed；网络固定/私网拒绝/跨源重定向/API 定向 6 passed（这些有重叠，不相加当总数）。累计独立本地测试用例25项通过，公开用例1项通过。未为本次记录重跑无变化的全部媒体测试。

### 本地证据及哈希（不上传二进制）

- runtime/acceptance/public-ui.png：83f8d35c355d7897e87dfe78f28c9a6d8ea75a3c1fa9da7d8bcaf133942aea5a
- downloads/Big_Buck_Bunny_1080_10s_1MB.mp4：38d763af0161e28145e6300d9a5b3b1e4a387ed8f6c4ba7ac1a5f2948d8fac51
- downloads/ui-acceptance/split.mkv：04739cef0fa84aaa6ae3dcf517f9d47814aad99f01c0c981fa6fd19db9800307
- runtime/public-acceptance.json：本地测试结果与状态事件，无登录凭据。

### 证据边界与保留限制

公开测试是在显式真实公网 IP 参数下通过；默认系统 DNS 仍有 Fake-IP，不声称默认网络已被修复。其他域名若同样返回保留地址，需真实 DNS 或各自已核实的 --resolve。IP 会变，证书与地址检查仍生效。V0.1 仍不含列表、登录、嗅探、恢复。ffprobe 是结构/预期流检查，不是全片无损证明。

本次仅停止创建的 fixture 服务，正式 8766 服务留给用户使用；测试临时目录由 harness 清理，最终产物保留。
