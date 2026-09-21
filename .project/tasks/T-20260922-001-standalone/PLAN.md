# 独立可移动 Mac App

PLAN_VERSION=v1
PLAN_STATE=SEALED
BASE_BRANCH=main
BASE_COMMIT=a8459dc88df389b28fe6237c3a37aadd800f9480
PROJECT_BRIEF=.project/BRIEF.md
BRIEF_VERSION=v4

## 1. 目标
将现有下载/转换 App 改造成可单独移动的 Apple Silicon Mac App，无外部 Python/Homebrew/项目依赖。

## 2. 范围与边界
修改 desktop/Main.swift、scripts/build_app.py 及打包审计/验证脚本、src/media_grabber 的数据路径/配置/迁移与启动适配、版本、README、问题记录、定向测试、技术方案和本任务控制记录。允许打包现有本机工具及闭包库、生成 App、在项目外暂存路径验收、写本用户 Application Support 数据并导入旧历史（只读备份原件）、默认下载文件夹、私有 PR 合流。无付费/公开发布/系统工具修改/Intel 支持。

## 3. 已确认事实与未知项
当前功能已验收；旧 App 需项目 .venv 和 Homebrew。Python3.12.9、FFmpeg8.1.1 实际存在；动态库闭包待构建判据验证。旧数据不嵌入 App，不删除原媒体。

## 技术方案采用与分工
采用方案 v5 S-01~05：原生壳+内置完整运行时，递归 Mach-O 相对重链，arm64、逐个签名并推导系统最低要求；Application Support 独立数据，Downloads 默认媒体，SQLite 只读 backup 导入且拒绝覆盖。Agent 自主实施与记录；用户无需安装 Python 或执行命令。不需要再批准哈希，沿用本项目直接执行授权，不能伪造 APPROVED_PLAN。

## 4. 路线、分支与原子步骤
1. 记录并封存方案/需求/计划，建 codex/standalone-mac-app 分支。
2. 实现数据目录/设置保存/历史导入；迁移先校验旧库、保持原件，失败不覆盖目标。
3. 原生壳从 Bundle 启动内置 Python，使用净化环境和包内工具；独立错误日志、菜单导入。
4. 构建内置运行时与 FFmpeg 闭包，审计绝对依赖、架构、签名和许可证。构建失败保留旧 App。
5. 定向迁移/API测试，包内真实转换及下载；移到项目外路径执行隔离验收、原生 UI，确认移动后历史保留。缺陷修复只重跑相关项。
6. 更新说明、问题证据；私有 Draft PR、候选核对、merge commit、控制记录收尾。

## 5. 验证矩阵
V1：迁移原件保留、损坏/未知/现存目标、配置原子保存；受影响 API。
V2：完整构建、动态依赖和符号链接闭包、codesign、包内 worker/FFmpeg、真实混合转换和网络下载。
V3：项目外路径实际启动 App，读取隔离证明没有宿主依赖；原生选择/转换/历史和重开。未在其他 Mac 实测要明确标注。

## 6. Git、发布与回退
精确暂存、私有 Draft PR 和 merge commit。App/用户数据不上传；共享历史 revert，旧生成 App 放 .project/backups/agent-created/ 可回退；数据导入不改原件、不删除媒体。

## 7. 完成标准
单独 App 可移动并独立启动；不要求项目目录授权；现有核心流程通过包内真实验证；历史/配置独立且导入可用；有用户说明和问题解决证据；私有合流并工作树 clean。

## 8. 执行授权
用户“改造成独立app”，结合先前“整理方案后直接改动，不找我批准”与自主完成记录要求，直接实施本范围。封存仅供一致性核对，不伪造精确批准回复。
