# 目录与资产归属

| 类别 | 位置与边界 |
| :--- | :--- |
| 现行独立 App | 根目录 `夜之主的工具箱.app`（唯一现行产物；构建缓存 `runtime/standalone-build/`、`runtime/swift-cache/` 完成后清理） |
| 业务与界面源码 | `src/media_grabber/`（网页界面在 `static/`）、`desktop/`（Swift 窗口/桥接/图标原图） |
| 构建与测试 | `scripts/`（打包、固定签名、独立包验证）、`tests/`（行为测试与自建测试服务） |
| 模型与运行环境 | 根目录 `模型/`（每项含 `00-模型说明.txt`）、`runtime/audio/.venv/`、`runtime/asr-evaluation/.venv/`、`runtime/local-tools/`、`runtime/browsers/`（共用资源，不打包进 App、不上传） |
| 用户媒体与数据 | 下载/转换输出至用户选定目录（默认 `~/Downloads/视频下载`）；App 设置、音色库、词表存于 `~/Library/Application Support/LocalMediaGrabber/`；CLI 状态独立于 `runtime/tasks.sqlite3` |
| 临时工作目录 | 每项下载 `.work/<任务ID>-<尝试号>/`、AI 导出 `.audio-export-*`、AI 试音系统临时目录 `media-grabber-audio-*`（仅清当前任务自身临时目录） |
| 用户原始材料 | `project_materials/local_only/`（保留原件、不上传） |

> 同级项目 `普罗斯佩罗的秘术` 通过其资源配置只读复用本项目的 `模型/` 与 `runtime/`，改动共享路径前需评估影响。
