# V0.4 网页嗅探验收

## 版本与授权

用户要求V0.4开始实施，延续免批准直接执行。BRIEF v7 / PLAN v1已联合封存，未伪造hash批准。Playwright1.63.0、pyee13.0.1、greenlet3.5.6；配套Chromium153.0.8010.12/revision1243；App0.4.0/build5，arm64/macOS26+。

## 已通过

- 定向回归：`pytest -q tests/test_sniffer.py tests/test_history_audio.py tests/test_api.py tests/test_core.py tests/test_v02.py tests/test_desktop_runtime.py`，66 passed，21.93秒，2条既有依赖弃用警告。
- 后续加入嗅探DNS回退通知和显示细化后，嗅探相关7项再次通过，6.00秒。
- 真正Chromium加载JS页面，捕获MP4、M4A、HLS、DASH，图片/分片过滤、URL去重；4类资源带网页cookie/referer下载成功，DASH手动选择音视频流并合并。数据库不含上下文/来源URL，重开要求重新嗅探。
- 保护manifest拒绝、私网目标拒绝、跨origin重定向不传Cookie/Authorization/Referer、启动中停止正常。
- 界面：隔离临时库执行打开网页嗅探→真实video元素加载→候选“解析并选择”→仅音频→M4A完成。未把该fixture当公网证明；初次fixture未声明UTF-8导致中文title乱码，fixture已补meta，产品使用网页实际解码标题。
- 原生App正常启动V0.4，真实点击打开用户QQ音乐链接，包内Chromium专用窗口正常出现；主界面显示正在发现媒体。
- 公网：MDN官方页面 https://interactive-examples.mdn.mozilla.net/pages/tabbed/video.html 使用公开CC0 flower视频，真实浏览器捕获并完整下载WEBM，ffprobe streams=[audio,video]、duration=5.059秒、bytes=554058。证据仅本地临时目录v04-public-m0253mf1/result.json，不上传媒体或带签名URL。
- 搬移：`scripts/verify_sniffer_bundle.py`将完整App复制至项目外含中文空格路径，净化PATH/PYTHONHOME/PYTHONPATH，验证包内Playwright路径、启动包内Chromium、捕获实际媒体、包内worker输出仅audio。结果：`/private/tmp/V04 独立嗅探 cs8ze41t/result.json`。
- 已完成包依赖闭包审计，104个原运行时Mach-O另加完整浏览器bundle；深度签名检查通过。最终构建后再补最终包证据。

## 失败与边界

- 前两次M4A发现失败是服务器audio/mp4a-latm别名遗漏；补齐后通过。
- 首次DASH用自动语言选择触发正常NEEDS_SELECTION，改为与产品一致的明确手动选音视频后通过，没有放宽语言判断。
- 初次浏览器打包审计对helper相对路径与括号文件名不兼容；修正审计工具后通过，不忽略外部依赖。
- 额外sandbox-exec文件拒读隔离使Chromium渲染进程崩溃，硬隔离这项未通过。对照正常启动和净化环境搬移链路通过；生产Chromium沙箱仍启用，没有以关闭浏览器沙箱换通过。
- 用户QQ音乐链接跳转songDetail/273453643后自动显示QQ/微信登录，歌曲信息加载中，未发现媒体。截至未登录验收没有完整音频下载证据。已向用户说明、保留窗口供其自行登录；不绕过登录、验证码、VIP或DRM。
- 本版本不含持久登录、直播、Service Worker专用媒体与WebSocket拼接；不保证所有网页可下载。网页窗口是App管理的专用Chromium窗口，不宣称嵌入WKWebView。

最终复核：搬移验收再次通过，证据 `/private/tmp/V04 独立嗅探 fpgdo1fu/result.json`。界面停止嗅探后候选消失、已完成音频记录保留；刷新后的完成记录显示实际00:02时长，布局截图已查看。补充过滤URL自身range/bytestart/byteend字节片段的判据，定向单元通过（1 passed），避免将明确片段当完整媒体。

最终完整成品（含字节片段过滤修正）构建成功，104个运行时二进制及完整浏览器依赖审计PASS；codesign --verify --deep --strict通过。

## 用户目标音频时长澄清

用户确认该QQ音乐链接预期时长为4分13秒（253秒）；这是用户提供的验收基准，尚未从目标媒体独立测得。5.059秒属于MDN公开测试视频，00:02属于隔离UI测试样本，两者均不是该QQ歌曲。当前专用网页仍显示登录/加载中，未捕获目标媒体，完整歌曲下载验收未通过；不能把试听片段当完整结果。待正常播放可用后继续捕获，检查音轨、完整文件及约253秒时长。

PR #5已合流，merge 619244367bfcd25a59bff49ba94d52c44bdd6317；本地main与origin/main一致、候选提交可达已核对。功能实现已交付，目标链接验收保留为阻塞中的活动任务。

## V0.4.1 独立嗅探页修订

- 用户要求嗅探与下载/转换并列，采用 BRIEF v8 / PLAN v2 / 方案v9；延续直接实施授权。
- 左侧独立「网页嗅探」，原生WKWebView嵌入App；地址栏、前后退、刷新、正常网页弹窗、主动分析、音视频候选、共用格式选择/保存位置/下载队列。切换功能保留本次会话，退出/关闭清除登录和候选。
- 回归46 passed（17.51秒，2条原有弃用警告）：native/sniffer/API/history_audio/desktop_runtime/v02；后续观察脚本跨域凭据和不改变fetch语义另作定向测试。
- 原生隔离验收：/login正常302并设置HttpOnly会话cookie，/watch实际WK播放3秒视频；「分析当前页面」发现MP4及M4A；切到格式转换再返回，网页/登录/候选保留；网页链接→第二页→后退成功；window.open真实原生弹窗→window.close成功。
- 真实界面分别选择视频、仅音频并完成下载。ffprobe：MP4 3.000秒 / 114836 bytes / video+audio；M4A 3.000秒 / 27627 bytes / audio。文件只在测试临时目录native-sniff-xcfs7lnn/output，不涉及用户媒体/保存设置。这些不是QQ253秒目标。
- 修复WK初始零尺寸/非layer容器的绘制问题：独立原生兄弟视图、非零初始尺寸、layer容器。真实截图已检查显示、视频控件与页面文字。
- WebKit对localhost会绕过代理：增加浏览器资源内容规则和导航公网域名检查、代理禁止failover；测试允许的fixture端点仅由Python测试构造，生产接口无法创建白名单。真实导航到其他本机端口被拦截并提示，原页面保持。首次规则用不支持的正则分支导致编译失败，拆分规则后原生加载通过。未放宽TLS或系统ATS。
- 关闭会话后网页/候选清空，重新打开测试受限页面未恢复先前登录媒体。用户数据不在测试会话内。
- 独立V0.4.1/build6完整构建：104个运行时二进制及浏览器依赖审计PASS，codesign --verify --deep --strict通过。正式App重启确认版本、既有已完成任务和保存位置保留。
- 正式App实际打开用户QQ短链接，跟随至songDetail/273453643，可见QQ网页和登录iframe；目标歌曲仍加载中且暂无媒体。完整253秒目标仍未验证。

最终原生定向测试：3 passed / 2.03秒，含观察脚本fetch语义与跨域凭据隔离；与46项回归存在重叠，不累加计数。保留系统ATS，未采用被自动审批拒绝的放宽项。
