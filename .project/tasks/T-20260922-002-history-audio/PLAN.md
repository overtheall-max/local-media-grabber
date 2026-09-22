# 清空记录与仅下载音频
PLAN_VERSION=v2
PLAN_STATE=SEALED
BRIEF_VERSION=v6
BASE_BRANCH=main
BASE_COMMIT=6857c17c7fcf048d44d90762241ae8dff522fcea

## 1. 目标
添加清空已结束下载记录、单视频和播放列表的视频/仅音频选择，更新独立App。
## 2. 范围与边界
允许修改core/store/engine/worker/media/app及static界面、相关测试、构建版本、README/问题记录/控制记录，重建本地App，私有PR合流。保留原媒体、活动任务、网络防护及独立包环境；不付费不公开发布。不直接清除用户记录；原生验证使用临时历史。
## 3. 已确认事实与未知项
V0.3独立包已交付；现有格式选择能下载独立音轨但没有显式模式，历史没有清空入口。需要处理合一源提取、无音频、语言及列表幂等/重启。
## 技术方案采用与分工
采用方案v7 H-01~H-03：事务删除attempts/downloads记录，不提供恢复；仅清空terminal且不在active/pending。Task.download_mode默认video，Literal API，音频优先原轨，合一源AAC/M4A192k，严格无视频产物probe。Agent完成实现/测试/重建/原生验收，用户免批准。
## 4. 路线、分支与原子步骤
1. 封存并创建codex/history-audio分支。
2. 实现Store清空与Manager锁、API鉴权，旧记录兼容。
3. 实现模式贯穿single/list/retry/worker、音轨优选和提取、真实格式展示。
4. UI增加模式和清空；定向真实HTTP媒体验证音视频、音频、列表、无声源及重启持久性。
5. 重建独立App并原生查看操作；保留现有用户数据。文档证据、私有Draft PR、merge commit与收尾。
## 5. 验证矩阵
V1：清空不改文件、活动任务保留、清空后重启、模式验证、API拒绝跨源；V2：真实HTTP合一/独立音频/无声样本及列表，仅音频产物必须只有audio，原视频模式回归；V3：独立App签名及原生界面，关键路径实操。
## 6. Git、发布与回退
精确暂存、私有Draft PR、候选核对、merge commit；媒体/DB/App不提交。共享历史revert，清空记录不可恢复，媒体文件保留；构建先完成再替换生成App。
## 7. 完成标准
清空持久有效且无恢复入口，文件不删且不打断活动任务；单视频/列表音频模式真实通过、静音明确报错；独立App更新、证据与问题记录、主分支同步clean。
## 8. 执行授权
用户“请添加功能，免批准”；不请求哈希批准、不伪造批准记录。

用户范围修订：不需要任何恢复已清空记录，删掉。延续免批准授权。
