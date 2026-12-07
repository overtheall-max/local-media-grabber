# 夜之主的工作台 项目规则

Apple Silicon Mac 自用独立媒体工具箱（`夜之主的工具箱.app`）：视频/音频下载、App 内网页嗅探、本地批量格式转换（含 ALAC）、AI 音频（Qwen Base/CustomVoice/VoiceDesign）与独立听写（Qwen/Zipformer/MLX Whisper）。

> 全局协作约定与工程准则已由 Antigravity 全局插件提供；本文件仅维护本项目入口、固定签名与资源边界。

## 关键入口

- 使用与构建说明：`README.md`
- 架构与接入方案：`docs/技术方案.md`、`docs/AI音频接入方案.md`
- 资产归属与目录边界：`.project/RULES.md`
- 需求与跨会话交接：`.project/BRIEF.md`、`.project/CURRENT.md`

## 核心保护红线

- **无覆盖与媒体保护**：所有下载、转换与 AI 音频导出均不得覆盖同名文件；清任务记录不删成品、设置与旧 `downloads/` 真实媒体。
- **固定签名与 App 产物**：根目录仅保留一个现行 `夜之主的工具箱.app`；重建时固定复用既有签名证书 `740A8821DB333935ED9D9063AB13A58FE65617A9` 与标识 `local.media.grabber`，不新建身份或改 TCC。
- **共用资源与隔离**：模型统一归根目录 `模型/`（每项含 `00-模型说明.txt`），运行环境在 `runtime/`，不打入 App、不上传、不自动下载；设置与音色数据位于 `~/Library/Application Support/LocalMediaGrabber/`。
- **第三方网页嗅探边界**：`desktop/MediaObserver.js` 注入任意第三方网页，其边界 `try/catch` 属外部不受信页面隔离，保留隔离；不读取其他浏览器登录态或绕过 DRM。

## 运行与验收命令

```bash
# Python 自动化测试（API、生命周期、格式转换、音频工作台、模型登记、听写）
.venv/bin/pytest -q tests/test_v02.py tests/test_api.py tests/test_app_lifecycle.py tests/test_audio_workspace.py tests/test_model_registry.py tests/test_dictation.py

# 前端逻辑单测
node --test tests/test_app_frontend.cjs tests/test_audio_frontend.cjs tests/test_dictation_frontend.cjs

# 重建并验证独立 Mac App（需改包内代码时）
.venv/bin/python scripts/build_app.py && .venv/bin/python scripts/verify_standalone.py
```
