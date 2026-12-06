# 开发与配置

本文针对本公开仓库代码；在线体验可能使用更新的版本。在线服务目前部署于腾讯云，仓库中的 Render 配置是可选方案。

## 开发与部署

Python 3.12，安装 `requirements-public.txt`，运行：

```sh
uvicorn public_server:create_app --factory --host 127.0.0.1 --port 8791 --workers 1 --timeout-graceful-shutdown 5
```

设置以下环境变量，不要将真实密钥写进代码或提交仓库：

- `KANSHAN_PUBLIC_ORIGIN`：网站准确的 origin，本地默认为 `http://127.0.0.1:8791`；公网必须 HTTPS。
- `KANSHAN_PUBLIC_MODEL_KEY`：DeepSeek 文本模型服务端密钥。
- `KANSHAN_PUBLIC_VOICE_KEY`：DeepSeek ASR/TTS 服务端密钥，独立配置。
- `KANSHAN_PUBLIC_DATA`：独立持久化目录，不可使用原桌面版的 data 目录。
- `KANSHAN_PUBLIC_CNY_PER_USD`：美元费用折算预算的保守系数，默认 8；不是实时汇率，应在部署前复核。
- `KANSHAN_TRUST_PROXY`：仅托管平台受信反向代理后设为 1；应用端口不得另外直接暴露给不可信客户端。

Render 使用 `render.yaml` 与 `Dockerfile.public`：单实例、Starter、1 GiB 持久盘。服务端密钥在控制台填写，origin 设置为实际分配的 HTTPS 域名。核算最新报价后再创建付费服务，服务器预算每月不超过 300 元；不自动升级。

公开服务器不导入原本机配置、数据库、登录态或工作台执行器。此目录复用桌面项目的模型适配、文稿校验和 Word 导出模块；公开会话与配额使用单独运行时。

## 费用与数据

全站每天预留费用总额不超过 10 元，按上海自然日重置。每访客每日 3 个任务、20 轮交互、5 分钟识别；全站同时运行 2 个任务。服务端在请求前预留上界，网络结果或费用未知时暂停新的付费调用，不能清库绕过。

匿名会话、任务和成果保留 24 小时（后台每分钟清理），用户可以主动清空。原始录音仅在处理内存中；合成音频缓存最长 10 分钟，费用台账不保存正文。IP 以服务器随机密钥 HMAC 摘要记录用于限流。原始应用日志不记录请求体或密钥；托管平台自身日志依其政策处理。生产备份的保留和删除策略须另行配置并向用户说明。

## 测试与限制

```sh
python -m unittest discover -s tests -p test_public_voice.py -v
python -m unittest discover -s tests -p test_zhihu_public.py -v
node tests/test_public_vad.mjs
```

自动化测试不是真人麦克风、扬声器回声或 Safari 验收。发布前还需实测这些项目及外网完整任务。当前开源 Kokoro 音色尚未启用，首发不下载模型到访客电脑。

源码公开供审阅，不代表第三方素材获得重新授权。刘看山形象源于知乎黑客松官方素材，仅作为赛事原型展示；商业使用或赛事外再分发需另核授权。见 [第三方素材说明](../THIRD_PARTY_NOTICES.md)。

## 知乎公共内容检索

配置 `KANSHAN_PUBLIC_ZHIHU_SECRET` 后，只有确认账户检索属于已包含额度、不会触发额外付费，再设置 `KANSHAN_ZHIHU_INCLUDED_QUOTA=1`。额度查询结果只是次数，不是免费证明。未确认计费时保持0，不调用。

只调用知乎搜索和对应额度查询，不调用关注、收藏、本人内容、发帖或其他个人接口。每个需要调研的任务最多1次搜索，取3条，每个公开实例每日最多30次。失败不自动重试，空结果会具体追问，不补假来源。后端校验引用原文匹配；页面和Word保留来源链接。搜索片段不等于全文或已核实事实。新启用知乎能力后，会再次取得访客的数据处理同意。
