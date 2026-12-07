# 当前状态

- **状态**：IMPLEMENTED_LOCAL（V0.8.4 / build 30，已重建并校验独立 App）
- **当前目标**：完成工作流 2.1.0 全面重整，修复遗留文案与静默吞错问题，使用固定证书重建 `夜之主的工具箱.app` 并完成独立搬移校验
- **授权与范围**：2026-12-07 全工作区重整与需求对齐修复（保留模型、推理环境、音色、用户设置与固定签名材料）
- **最新成果**：
  - 已修复 `desktop/AudioCapture.swift` 中两处旧称“视频下载”提示为“夜之主的工具箱”，并同步 `README.md`、`docs/技术方案.md`、`docs/AI音频接入方案.md` 消除旧 `.project/CURRENT.txt` 死链与精简审查包过时措辞
  - 已消除 `src/media_grabber/voices.py`、`audio.py` 静默吞错并将 `native_sniffer.py` 捕获收窄至 `PolicyError`；保留 `desktop/MediaObserver.js` 第三方页面隔离边界
  - 已使用固定签名身份（`Local Media Grabber Development` / `local.media.grabber`）重建 `夜之主的工具箱.app`（`BUNDLE_DEPENDENCY_AUDIT=PASS`、`codesign --verify --deep --strict` 通过），独立搬移隔离验收 `verify_standalone.py` 三项全过（`BUNDLED_CONVERSION_10=PASS`、`BUNDLED_PUBLIC_DOWNLOAD=PASS`、`BUNDLED_HISTORY_RESTART=PASS`）
  - 已清理 `downloads/` 中 313 MB 历史 v0.2 测试媒体与 `runtime/standalone-build` / `runtime/swift-cache` 构建缓存
- **未决项 / 阻塞**：待用户日常双击打开验证真实麦克风/系统声音权限弹窗；待按需推送 `origin/main`
- **下一步**：按用户后续功能需求迭代
- **更新日期**：2026-12-07
