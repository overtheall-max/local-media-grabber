# 视频下载

本地自用媒体解析、浏览器嗅探、下载与整理工具，以 yt-dlp 为主路径，统一任务管理并通过 FFmpeg/ffprobe 验证最终文件。

## 项目首页

- [需求与验收](.project/BRIEF.md)：你要什么、约束是什么。
- [技术方案](docs/技术方案.md)：专业问题、实现路线、选型依据、工具与人机分工。
- [当前进度与下一步](.project/CURRENT.txt)：当前阶段、任务计划和恢复入口。

刚创建时需求和方案都是草案。Agent 应主动调查并形成项目特定的方案，不能把模板存在当成分析完成。方案可以直接修改，也可以通过对话提出调整。

## Agent 入口

以本目录为 Codex Primary 后说：

```text
读 AGENTS.md，继续本项目。
```

Agent 读取 PROJECT、BRIEF、技术方案、CURRENT、RULES 和当前任务，从已有阶段继续：补充需求 → 专业问题拆解 → 调查与技术方案 → 用户审查修改 → 具体执行计划 → 已授权实施。已确认的信息不重复询问；只有草案时不直接实施产品目标，已有完整方案和执行授权时不重新走一遍需求确认。

## 项目标识

- 项目类型：`software-app`
- 工作流版本：`1.3.0`
- GitHub：`https://github.com/overtheall-max/local-media-grabber`
