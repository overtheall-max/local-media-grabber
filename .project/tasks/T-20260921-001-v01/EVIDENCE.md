# V0.1 验证证据

状态：实现与本地验证已推进，公开媒体和实际 UI 验收仍未完成；不得标记任务 DONE 或合流。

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

## 未通过/未取得

1. 公开样本：RUN_PUBLIC=1 pytest tests/test_public.py 失败于解析阶段；进一步只读诊断发现 test-videos.co.uk 系统 DNS 为 198.18.0.58 / ::ffff:0:c612:3a。严格网络检查拒绝非公网地址。样本 URL 为批准页面列出的 Big_Buck_Bunny_1080_10s_1MB.mp4。没有成功下载文件，不以 fixture 成功替代。
2. UI：已写简单 Web UI 并启动真实 fixture 服务；应用尝试按启动流程打开浏览器。CUA 返回 Mac locked，无法观察页面或截图。没有实际 UI/视觉通过证据。

## 恢复动作

- 用户将测试域名设为真实公网 DNS 后，仅重跑公开测试并实际 UI 闭环；不重复未受影响的全套 Core。
- 用户解锁后，用当前测试服务打印的本地 split.mpd 进行界面格式选择和下载，核对页面阶段与实际产物；服务器若需重启，重新使用启动入口产生随机会话。
- 公共测试或 UI 未通过时保持 Draft PR，不合流，不 task-close。

## 候选交付

私有 Draft PR：https://github.com/overtheall-max/local-media-grabber/pull/1

实现候选：6977eeec7a8b8118cd02d403bfe0b95cf2b5561d。后续纯记录提交不重复行为测试；PR 未合流，任务未完成。
