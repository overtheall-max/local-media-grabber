# 独立 Mac App 技术方案

2026-09-22，方案 v5，READY_FOR_PLAN。目标为当前 Apple Silicon Mac 的可移动独立 App。

| 决定 | 方案、依据和关键约束 | 验证 / 改选条件 |
|---|---|---|
| S-01 运行时 | 保留原生 Swift/WKWebView，内置现有 Python 3.12.9、标准库和固定已安装依赖。相比 PyInstaller 不改变 worker 的 python -m 入口，不安装额外打包器；相比链接外部 .venv 真正解除路径依赖。设置私有 PYTHONHOME/PYTHONPATH、禁用用户 site/字节码，不继承开发环境。 | 搬到中文和空格路径，模块均来自 App 或系统；worker 可启动。 |
| S-02 媒体工具 | 内置现有 FFmpeg/ffprobe 及递归非系统 Mach-O 依赖，以 @loader_path 相对链接，处理同名不同库、arm64 架构和逐个签名。仅 /usr/lib、/System/Library 允许外部动态依赖。保留许可证和构建来源清单。 | 全闭包 audit、签名验证、真实转码/音视频合并；任一未解析路径构建失败。 |
| S-03 数据 | 不写 App 包；Application Support/LocalMediaGrabber 保存 DB、设置、日志；默认 Downloads/视频下载。旧 SQLite 经只读 backup + integrity_check + schema 核对导入，目标已存在拒绝覆盖，原件保留。菜单选择旧历史文件后重启服务，数据不随 App 移动丢失。 | 首次/重复/未知 schema/损坏库、重开历史；打包不含历史或媒体。 |
| S-04 发布 | 无付费证书，ad-hoc 签名本机交付；构建在暂存目录完成再替换旧生成 App，旧启动器保留可回退。不公开上传 App。最低系统版本按依赖 Mach-O 实际要求计算，不虚报兼容旧 macOS。 | codesign verify；保留版本/架构/依赖清单。Intel 和其他 Mac 实机未验证。 |
| S-05 端到端 | 在项目外目录启动 App；移除环境中 Homebrew/开发路径，权限允许时使用 sandbox-exec 拒绝读项目/.venv/外部 Python/Homebrew，真实本地混合转换与网络解析/短媒体下载；原生窗口验收。 | 结构 audit 与真实运行分开记证据，不用宿主工具的成功代替包内工具。 |

Python 标准库原有 Tcl/Tk/idle/测试不属于产品能力，可去除以缩小闭包；所有运行依赖保留 metadata 许可证。安装包不带用户资料、缓存、历史。Agent 完成实现、构建、迁移和真实验证，用户直接使用成品，不需要再次批准。未决项仅为动态闭包兼容与原生启动，均以构建/运行判据关闭，失败保留旧 App。

依据：[Python 3.12 环境变量](https://docs.python.org/3.12/using/cmdline.html)、[Apple bundle 内容布局](https://developer.apple.com/documentation/bundleresources/placing-content-in-a-bundle)。本机 otool 已证实原 Python 依赖 /Library/Frameworks、FFmpeg 依赖 Homebrew 动态库，不能只复制可执行文件。
