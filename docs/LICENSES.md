# 第三方许可证与上游条款

## 本项目

PaperForge 论文工坊以 **《非商业使用许可 1.0》** 发布（见仓库根目录 [LICENSE](../LICENSE)：允许个人学习、教学、科研、公益与免费帮人；**禁止**出售、收费、付费代写与任何商业使用）。原 `thesis-format-dxat` 排版 Skill 资料保留在 [`references/`](../references/) 与 `scripts/merge_thesis.py`，同样适用该非商业许可。下表列出的第三方依赖保留各自原许可证（多为 MIT），与项目自身的许可相互独立。

## 运行时依赖（Python）

版本为 `pyproject.toml` 中的最低要求；实际许可证以各依赖发布包为准。

| 依赖 | 用途 | 许可证 |
| --- | --- | --- |
| FastAPI | HTTP API 框架 | MIT |
| Uvicorn | ASGI 服务器 | BSD-3-Clause |
| python-docx | Word 文档读取/生成 | MIT |
| pypdf | PDF 文本解析 | BSD-3-Clause |
| lxml | XML 处理 | BSD-3-Clause |
| httpx | 上游/学术源 HTTP 客户端 | BSD-3-Clause |
| SQLAlchemy | ORM / 数据库访问 | MIT |
| cryptography | Fernet / RSA / 签名验签 | Apache-2.0 OR BSD-3-Clause |
| reportlab | PDF 报告生成（内置 CID 字体 STSong-Light） | BSD-3-Clause（ReportLab 开源版） |

可选依赖：`pytest`（MIT，开发测试）、`pytest-cov`（MIT）、`psycopg`（LGPL-3.0，PostgreSQL 驱动，仅在安装 `.[postgres]` 时引入）、`PyMySQL`（MIT，MySQL 驱动，仅在安装 `.[mysql]` 时引入）。

## 测试/开发依赖（不随运行时分发）

- Node.js 22 + `node:test`：SDK 测试（Node.js 为 MIT 类许可）。
- 本地端到端验证临时使用 `jsdom`（MIT）；仓库不包含其代码或依赖。

## 内置规则与字体

- `paperforge/data/profiles/dxat.json`：根据公开的滇西应用技术大学毕业论文格式要求整理；不包含学校官方模板文档本体。如学校规则调整，请以学校最新文件为准并在后台更新规则。
- `paperforge/data/profiles/generic.json`：通用中文学位论文规范，由本项目编写。
- PDF 中文使用 ReportLab 内置 `STSong-Light` CID 字体，不随仓库分发字体文件；如需其他字体请自行确认授权。

## 外部服务与数据源条款（不包含在本仓库许可内）

| 服务 | 用途 | 条款提示 |
| --- | --- | --- |
| PaperPass 公共库代理/上游 | 公共库查重 | 需自行与上游/代理渠道签约，遵守其 API 协议、最低限价（约 ¥1.40/千字）与数据留存披露要求；**本仓库不提供任何 PaperPass 账号、令牌或真实结果，Mock 模式仅为演示且明确标注非真实结果** |
| OpenAlex | 公开学术源题录/摘要 | 遵循 OpenAlex 使用条款；建议配置 `PAPERFORGE_ACADEMIC_MAILTO` 进入 polite pool |
| Crossref | 公开学术源元数据 | 遵循 Crossref REST API 条款；建议配置 mailto |
| Semantic Scholar | 公开学术源元数据 | 遵循 Semantic Scholar API 使用条款与速率限制 |
| 微信支付 v3 | 收款 | 需完成商户资质、APIv3 密钥与平台证书配置，遵守微信支付商户协议 |
| 支付宝当面付 | 收款 | 需完成支付宝开放平台应用与密钥配置，遵守支付宝开放平台协议 |
| 易支付（EPay）聚合 | 收款 | 需自行选择合规服务商并遵守其协议 |
| 外部 AIGC / LLM 服务（可选） | 疑似度参考 / 润色 | 需自行确认服务商条款与数据处理规则；配置后才发送文本 |
| 知网（CNKI） | — | **明确不接入**；代码会拒绝含“知网/cnki”的上游配置与名称 |

## 合规声明

- 本软件为通用技术工具，不构成任何学术不端帮助或检测结论背书。
- 使用本软件搭建对外服务的主体应自行完成当地要求的备案、隐私政策公示、用户协议、支付与退款规则、投诉处理机制，并遵守上游服务协议。
- 报告均附免责声明：结果为提交前自查参考，不等同于学校或官方检测机构结论；不承诺降低 AIGC 率或保证通过任何检测。
- 如发现依赖许可证或条款变更，请以对应项目最新发布为准，并及时更新本文件。