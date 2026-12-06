# 第三方来源与使用边界

## 刘看山形象

素材来自知乎黑客松 S3 官网：https://hackathon-s3.event.zhihu.com/assets/kanshan-track-companion-decorated.png

本仓库用于赛事作品展示，素材非本团队原创，不随代码授予再许可。比赛外商业使用需另行确认授权。保留原始图片，页面动作由 CSS 与实际音频状态实现。

## Python 与 Web 依赖

依赖锁定清单见 requirements-public.txt，各自依其上游许可证使用。核心包括 FastAPI（MIT）、Uvicorn（BSD）、python-docx（MIT）及其传递依赖；分发时应保留软件包内 LICENSE/NOTICE。

## 语音与模型

首发通过 DeepSeek 官方 API 调用，须使用有权提供公开服务的开发者账号，并遵守提供方条款。密钥不包含在源码中。

Kokoro 是后续可替换语音方向，当前不包含其代码、模型权重或音色。接入前应核验固定版本的代码、模型与音色来源及许可，不能仅依据 GitHub 仓库可下载就视为无限制授权。
