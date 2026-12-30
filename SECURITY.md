# 安全策略（Security Policy）

## 支持范围

安全修复优先覆盖默认分支（`main`）上的最新版本。历史版本可能不再获得安全更新。

| 版本 | 支持状态 |
| --- | --- |
| 2.0.x（当前） | 接受安全修复 |
| 1.1.x / 1.0.x | 仅建议升级，不再单独修复 |
| < 1.0（旧版 DXAT Skill） | 不再单独维护，请升级到 PaperForge 2.x |

## 负责任披露

请**不要**在公开 Issue 中发布可直接利用的漏洞细节、凭据、访问令牌、私有链接、真实用户数据或 PoC 载荷。

优先使用 GitHub 的 **Private vulnerability reporting** 或 **Security Advisory**（如仓库已开启）。若不可用，请通过 GitHub 私信仓库维护者，并包含：

- 简明的问题描述、受影响版本或提交号；
- 影响范围与前置条件（是否需要登录、管理员权限、特定配置等）；
- 不暴露真实凭据或第三方数据的复现步骤；
- 可选的修复或缓解建议。

在公开披露前请给予合理的排查与修复时间；不要测试你不拥有或未获明确授权的系统与数据。

## 安全设计基线（PaperForge 1.1）

- **默认密钥与账号**：`PAPERFORGE_SECRET_KEY`、`PAPERFORGE_ADMIN_PASSWORD`、`PAPERFORGE_MOCK_PAY_SECRET` 在默认/演示配置下可用，但**生产必须通过环境变量覆盖**，并在 HTTPS 下部署；`paperforge doctor` 会提示仍在使用默认密钥或默认管理员密码。
- **鉴权**：所有业务接口（检测、报告、支付、自建库、改写、排版、投诉）均要求 Bearer Token；后台接口要求管理员角色；越权访问按资源不存在（404）处理，避免泄露 ID 是否有效。
- **支付回调**：微信/支付宝/易支付/模拟支付均校验签名与金额；回调幂等，重复通知不会重复入账；已支付订单不可重复支付；失败任务支持管理员全额/部分退款并留痕。
- **上游凭据**：PaperPass、支付网关、外部 AIGC/LLM 的密钥在数据库中加密存储（`cryptography`），管理后台只回显脱敏信息；接口禁止配置指向知网/CNKI 的上游。
- **隐私红线**：用户上传论文仅在内存/受控临时目录中解析与检测，检测完成后不保留原文；数据库不保存原文正文、只保存任务元数据、订单、摘要与结构化报告片段；临时缓存有 TTL 并由后台任务定时清理；报告下载与删除受用户归属校验。
- **限价保护**：PaperPass 售价不得低于 1.40 元/千字（`paperpass_floor_cents=140`）；后台保存低于限价的定价返回 422 `below_price_floor`。
- **上传与解析（1.1 加固）**：限制文件类型（.docx/.pdf/.txt 等）与大小（默认 30MB）；除扩展名外校验文件魔数与内部结构（伪 docx / 损坏 PDF 直接拒绝）；docx 限制 ZIP 条目数（≤512）、总解压体积（≤200MB）、大条目压缩比（>120 拒绝，防压缩炸弹），要求包含 `[Content_Types].xml`，XML 解析禁用实体解析/DTD/网络访问并拒绝超大条目；文本支持 UTF-16 BOM，拒绝含 NUL 的二进制伪装文本；加密/损坏 PDF 明确报错；解析全程内存，不把原始文件直接持久化到公开目录；错误信息不回显服务器内部路径或堆栈。
- **HTTP 安全头**：默认返回 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、Referrer-Policy 等；CORS 仅暴露所需下载头（如 `Content-Disposition`、`X-PaperForge-Rewrite-Report`）。
- **前端**：统一转义动态内容（`esc`），避免把用户/上游文本直接拼接为 HTML；敏感操作（退款、删除库、清缓存）二次确认。

## 凭据与密钥处理

- 绝不提交 API Key、密码、访问令牌、私钥、含凭据的生产 URL 或真实用户数据；`.env`、`var/`、本地数据库与缓存已在 `.gitignore` 中排除。
- 怀疑密钥泄露时请立即轮换/吊销；仅从最新提交删除并不能使其失效，Git 历史仍可检出。
- 日志、截图、故障报告与支持请求中请对敏感值打码。
- 第三方服务（PaperPass、微信支付、支付宝、易支付、OpenAlex/Crossref/Semantic Scholar 等）的真实凭据由部署方通过环境变量或后台配置注入，仓库不内置任何真实凭据。

## 依赖与供应链

- Python 依赖在 `pyproject.toml` 中声明，CI 覆盖 Python 3.10–3.12 与 Node 20 SDK 测试。
- 生产镜像见 `Dockerfile`：基于 `python:3.12-slim`，以非 root 用户 `paperforge`（uid 10001）运行，数据卷 `/data`。
- 发布前执行 `pytest`、SDK 测试、打包校验与冒烟测试；正式上线前请按 `docs/DEPLOYMENT.md` 的安全清单复核。

## 已知边界（如实说明）

- 仓库内置的支付、PaperPass、外部 AIGC/LLM 默认均为 **Mock / 离线适配**，用于演示与验收测试；真实商户号、PaperPass 商务账号需部署方自行申请并配置后联调。
- 默认使用 SQLite + 进程内任务队列，单进程/单 worker 语义；多实例部署请切换 PostgreSQL/MySQL 并接入独立队列与共享缓存（见 `docs/ARCHITECTURE.md`、`docs/DEPLOYMENT.md`）。
- 本项目的 AIGC 预检为启发式文本特征分析，不替代任何官方检测系统；公开学术源预检只覆盖 OpenAlex / Crossref / Semantic Scholar 的开放元数据与摘要，不等同于商业查重库。