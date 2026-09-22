# V0.3.1 验收证据

用户直接授权增加清空和视频/仅音频模式，随后明确删除恢复功能。保留封存的BRIEF v5/PLAN v1，修订为BRIEF v6/PLAN v2；不伪造哈希批准。

## 定向验证

- `.venv/bin/pytest -q tests/test_history_audio.py tests/test_core.py tests/test_api.py tests/test_v02.py`：51 passed，17.08秒，2条既有依赖弃用警告。
- HTTP真实MP4、M4A、HLS仅音频完成；三条列表两成功、一条静音ERR_NO_AUDIO；原视频/列表失败重试回归通过。
- 清空只删terminal且不在active/pending，不影响转换页记录；重启仍无已清空记录；数据库downloads/attempts实际删除；文件哈希不变。恢复路由404。
- `node --check`、`git diff --check`通过。

## 界面与独立包

- 隔离临时服务http://127.0.0.1:8767使用专用测试数据库；通过界面选择仅音频、解析本机HTTP真实sample.mp4、点击仅下载音频，页面显示sample.m4a完成与AAC提取提示。实际ffprobe streams=['audio']。
- 用API清空该隔离库的2条临时记录，返回cleared=2/files_preserved=true；界面自动显示“暂无记录”，输出SHA-256不变。没有声称点击清空按钮的UI验收；API行为与界面刷新分别验证。
- 用户现有历史与媒体未清空。新版独立App重新构建，100个Mach-O依赖闭包审计PASS，`codesign --verify --deep --strict`通过。版本0.3.1/build4。
- 本次不重复未改变的V0.3搬移隔离全套验收；不新增公网全站兼容性声称。

## 现场升级兼容修正

重开最终包时用户数据库已含上一临时版本清空产生的hidden标记，首次启动报Task构造未知字段。保留只读兼容过滤hidden的加载规则，不恢复这些记录、不重新提供恢复接口；新清空仍实际删除记录。补充旧标记重启回归后重新打包，不能把首次启动失败计为通过。

兼容修正后8项相关测试通过（4.24秒）；重新构建/签名验证通过。实际独立App正常重开，V0.3.1、仅“清空已结束记录”且无恢复按钮；原生选择“仅下载音频”成功，最高画质禁用。
