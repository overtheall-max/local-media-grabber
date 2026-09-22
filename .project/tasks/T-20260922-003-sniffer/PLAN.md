# V0.4 网页嗅探
PLAN_VERSION=v1
PLAN_STATE=SEALED
BRIEF_VERSION=v7
BASE_BRANCH=main
BASE_COMMIT=25704bbe83ccbdd49293e7672df1bad0e8b6c121

## 1. 目标
独立App完整交付网页播放、媒体捕获、选择和安全上下文下载，无需Agent。
## 2. 范围与边界
允许src、desktop、scripts、tests、pyproject/requirements.lock、README、技术方案与问题记录及当前任务控制文件；安装官方Playwright和Chromium到项目环境并打包、真实UI/临时媒体测试、私有Draft PR合流。无付费或公开发布，不改用户历史/原媒体，不读现有浏览器凭据，不绕过DRM/TLS。
## 3. 已确认事实与未知项
现有Python worker/下载队列/安全DNS/Swift壳均已验证。官方API支持隔离context、响应监听与cookies；PyPI Playwright1.63.0可用。实际浏览器打包签名/代理兼容待阶段验证，不通过则修复，不用依赖系统Chrome的半成品替代。
## 技术方案采用与分工
采用方案v8 SNIFF-01~06：受控Chromium专用窗口、单会话100候选、loopback认证代理+精确公网连接、内存上下文和作用域cookie、受保护manifest拒绝、既有下载验证；完整浏览器随包。Agent连续实施和验收，用户已授权免批准。
## 4. 路线、分支与原子步骤
1. 封存计划并建codex/v04-sniffer，安装锁定Playwright与浏览器，核实架构与许可。
2. 实现安全代理、候选检测与会话服务；真实浏览器fixture网络验证。
3. 接入内存上下文、worker与敏感信息脱敏，视频/仅音频/重启行为测试。
4. UI嗅探区及API，真实页面操作、候选选择和下载实测。
5. 打包0.4.0，包外浏览器启动、依赖/签名及原生交互验收；问题记录、私有PR、merge commit及收尾。
## 5. 验证矩阵
V1：识别/去重/保护标记/URL脱敏/凭据作用域/生命周期。V2：真实Chromium JS请求、HTTP/HLS/DASH下载、上下文资源、恶意私网和跨源、原功能定向回归。V3：完整App打包/签名/移动独立启动及原生界面，不将fixture当全站兼容。
## 6. Git、回退与失败路径
精确暂存、私有Draft PR、最终head核对、merge commit。构建失败保留旧成品，共享历史revert；依赖临时缓存忽略Git，不上传网页上下文或媒体。封存范围内技术修复自主记录。
## 7. 完成标准
真实网页发现媒体并进入格式选择/下载，上下文资源成功、无敏感信息落库、私网拒绝、独立App无需外部浏览器或Agent；已有音频/清空/转换回归通过、文档及主分支同步。
## 8. 执行授权
用户“那就开始做吧，v0.4”，延续此前项目目标完成前免批准、自主决策记录授权。APPROVED_PLAN不伪造哈希。
