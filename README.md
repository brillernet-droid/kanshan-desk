<p align="center">
  <img src="web/assets/kanshan.png" alt="看山同桌角色形象" width="160" />
</p>

<h1 align="center">看山同桌 · Kanshan Desk</h1>
<p align="center"><strong>把事情交代给看山，把时间留给自己。</strong></p>
<p align="center">一个用自然语言交代任务、通过追问补齐要求、交付真实文件的电脑伙伴。</p>
<p align="center">
  <a href="https://154.8.219.68">在线体验</a> ·
  <a href="#开始体验">如何使用</a> ·
  <a href="docs/DEVELOPMENT.md">开发文档</a> ·
  <a href="https://github.com/brillernet-droid/kanshan-desk/issues">反馈问题</a>
</p>

---

本项目为 [知乎黑客松 S3 · 湾区共创季](https://hackathon-s3.event.zhihu.com/) 参赛项目，探索软硬件协同的 AI 工作伙伴。

## 开始体验

**[打开看山同桌 →](https://154.8.219.68)** 无需登录或填写 API Key，限量体验。

1. **交代任务**：输入要做的事情，可以附上材料、用途与想要的文件格式。
2. **补充要求**：看山在缺少关键信息时追问，继续回答即可。
3. **领取成果**：在「任务」查看结果，下载生成的文件。

例如：“查找知乎上关于语音助手交互体验的公开经验，整理三条建议，保留来源，生成 Word。”

在线入口目前为 HTTPS IP 测试地址。

## 看山能帮你做什么

| 能力 | 用法 |
| --- | --- |
| 整理与改写 | 把你提供的文字变成更清楚的材料、方案或提纲 |
| 自然语言追问 | 补齐影响执行的要求，不用重填一整套表单 |
| 知乎公开内容检索 | 查找相关经验，在结果中保留来源链接 |
| 文件交付 | 生成可下载的 Word 文稿或 CSV 表格 |
| 轻量工作界面 | 「同桌、任务、设置」三个入口，专注交代和交付 |

涉及论文、决策等重要用途时，请复核原始来源。

## 从一句话到一个成果

```mermaid
flowchart LR
    A[交代任务] --> B[理解要求]
    B --> C{需要补充?}
    C -->|需要| D[追问并接收回答]
    D --> B
    C -->|不需要| E[整理材料 / 检索资料]
    E --> F[生成与检查]
    F --> G[下载文件]
```

看山同桌面向软硬件协同的工作伙伴。当前先提供网页体验；实体设备与 Mac 常驻唤醒是后续方向。

## 本地开发

运行环境与服务端配置见 **[开发文档](docs/DEVELOPMENT.md)**。
模型和语音服务需要由部署者配置有权使用的服务端凭据；普通体验用户无需配置。

- 公开版入口：`public_server.py`
- 网页界面：`public_web/`
- 业务能力：`engine/`
- 自动化测试：`tests/`

本仓库是公开源码快照，在线体验可能使用更新版本。

## 参与改进

欢迎通过 [Issues](https://github.com/brillernet-droid/kanshan-desk/issues) 提交体验反馈、复现步骤与建议。提交代码前请阅读 [贡献指南](CONTRIBUTING.md)。

如果看山对你有帮助，欢迎 Star，也欢迎告诉我们你希望交给它完成什么事情。

## 维护者与致谢

维护者：[Liu,Shuning](https://github.com/brillernet-droid)（[@brillernet-droid](https://github.com/brillernet-droid)）。

### 团队成员

| 姓名 | 学校 | 分工 |
| --- | --- | --- |
| XU,Ruiheng | 中山大学 | 硬件工程师 |
| LIU,Xinyu | 北京大学 | 算法工程师 |
| Wei,Yan | 北京体育大学 | 产品测试与开发 |

欢迎产品、设计、开发、测试和内容等不同形式的贡献。

感谢知乎黑客松提供的创作场景与刘看山形象素材，以及项目依赖的开源工具。角色素材来自知乎，不代表本项目由知乎官方出品或背书。

## 许可与素材

本仓库目前公开供审阅，尚未指定项目代码的开源许可证；不标注 MIT 或 Apache-2.0 授权徽章。第三方依赖遵循各自许可，刘看山形象不随代码授予再许可。详见 [第三方来源与使用边界](THIRD_PARTY_NOTICES.md)。
