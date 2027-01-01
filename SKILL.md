---
name: thesis-format-dxat
description: |
  PaperForge 论文工坊（原滇西大论文排版 Skill 全面升级）：免费论文体检 2.0（可编辑 Word 报告）、参考文献工坊（GB/T 7714 规范化与 Word 清单）、论文多引擎查重（PaperPass 公共库代理 / 公开学术源预检 / 自建库纵横互查 / AIGC 预检）、辅助改写、学校规则 Word 排版、Web 工作台与 HTTP API。适用于需要论文体检、结构/引用/格式预检、参考文献整理、论文排版、查重、AIGC 检测、自建库互查与论文工坊平台开发的场景。触发词：论文体检、参考文献整理、GB/T 7714、毕业论文排版、论文查重、AIGC检测、AI率检测、自建库查重、横向互查、论文改写、滇西大模板、学位论文排版、PaperForge、thesis formatting。
---

# PaperForge 论文工坊（Skill 入口）

本项目既是可上传安装的 AI Skill，也是完整的论文工坊平台（Python 包 `paperforge`）：同一套引擎既可通过命令行/本 Skill 离线使用，也可通过 Web 工作台、HTTP API 与 JS SDK 接入网站商业化运行。

> 唯一事实来源是仓库代码与文档；如果本文件与 `python -m paperforge <cmd> --help` 不一致，以 `--help` 为准。

## 何时使用

- **免费论文体检 2.0**：对 `.docx / .pdf / .txt / .md` 做结构（含摘要/关键词/顺序）、引用（含重复/跳号/顺序/体例）、行文（含口语化/套话/绝对化）、学术规范（含图表标题引用）四维自检，输出百分制体检单、优先修改清单、Markdown 与**可编辑 Word 报告**；免登录、不落盘、本地离线可用（`paperforge preflight [--docx]`）。
- **参考文献工坊**：粘贴文献列表或上传整篇论文，自动抽取「参考文献」章节，按 GB/T 7714 常见格式规范、推断文献类型、检测缺项/重复/编号问题并从 `[1]` 重编号，可导出可编辑 Word 清单（`paperforge refs`）。
- **Word 论文排版**：按滇西应用技术大学（`dxat`）或其他学校规则（`generic` / 自定义 JSON）对 `.docx` 排版，输出排版文件与校验报告。
- **查重与预检**：对 `.docx / .pdf / .txt / .md` 做 PaperPass 公共库、公开学术源、自建库、AIGC 多引擎检测，输出 HTML / Markdown / PDF / Word（.docx） / JSON 报告（AIGC 引擎为 `aigc-heuristic-2.0`，含 9 类可解释信号与扩展指标；上传做魔数/结构/压缩炸弹/XXE 防护）。
- **自建库互查**：把多篇往届/班级论文作为库，纵向比对新论文，或同批次横向两两互查。
- **辅助改写**：在不改变原意、保留数字与文献引用的前提下降低模板化表达，支持纯文本和 Word 段落级改写。
- **平台化使用**：启动 Web 工作台/API，提供注册登录、上传检测、Mock/微信/支付宝/易支付、双维度报告、自建库、排版、投诉与后台管理。

## 环境与安装

```bash
pip install -e .                 # 开发安装，得到 paperforge 命令
paperforge --version
paperforge doctor                # 检查依赖、数据目录、密钥与默认密码风险
```

- Python ≥ 3.10；核心依赖：`python-docx`、`pypdf`、`lxml`、`httpx`、`SQLAlchemy`、`cryptography`、`reportlab`、`fastapi`、`uvicorn`。
- 不需要前端构建工具：Web 工作台为原生静态 SPA，由 FastAPI 直接托管。
- Docker 部署见 `Dockerfile`、`docker-compose.yml`，完整说明见 `docs/DEPLOYMENT.md`。

## 命令行速查（离线 Skill 形态）

### 1. 免费论文体检 2.0

```bash
# 终端摘要（结构 / 引用 / 行文 / 学术规范）
paperforge preflight 我的论文.docx

# 导出完整 JSON、Markdown 与可编辑 Word 体检报告
paperforge preflight 我的论文.docx --json preflight.json --md preflight.md --docx preflight.docx
```

- 引擎 `preflight-2.0`，四维评分：结构 40、引用 25、行文 20、学术规范 15；报告含 `score / grade / dimensions / structure / citations / writing / compliance / actions / markdown`，新增摘要/关键词、结构问题、重复文献、编号跳号、首次引用顺序、口语化/套话/绝对化提示与图表标题引用检查。
- 仅内存解析、不写数据库；免费、无需登录。边界：不替代学校审查、正式查重或 AIGC 检测。详见 `docs/PREFLIGHT.md`。

### 2. 参考文献工坊

```bash
# 粘贴文本快速整理
paperforge refs --text "[1] 王明. 农村物流基础设施对农产品上行的影响. 农业经济问题, 2021, 43(5): 88-96."

# 上传整篇论文（自动抽取参考文献章节），导出 JSON / Markdown / 可编辑 Word 清单
paperforge refs 我的论文.docx --json refs.json --md refs.md --docx refs.docx
```

- 引擎 `references-1.0`；支持 `[n]` / `n.` 编号与多文献拆分、无类型标识时推断 `[J]/[M]/[D]/[C]/[N]/[R]/[S]/[P]/[EB/OL]`、缺项提示、重复文献（签名+DOI）、编号重复/跳号/混用检测、从 `[1]` 重编号；仅内存处理、不落盘。详见 `docs/REFERENCES.md`。

### 3. 学校规则排版

```bash
# 只做预检：输出字体/字号/行距/章节完整性等问题，不修改 Word
paperforge format 论文.docx --profile dxat --dry-run

# 正式排版（保留用户文字，只改格式；自动处理三线表/页眉）
paperforge format 论文.docx --profile dxat -o 论文_排版.docx \
  --meta 姓名=张三 --meta 学号=20230001 \
  --report-json 排版报告.json

# 缺少封面时按规则生成（可选）；自定义学校规则
paperforge format 论文.docx --profile-file 我的学校规则.json --generate-cover

# 规则管理
paperforge profile list
paperforge profile show dxat
paperforge profile validate 我的学校规则.json
paperforge profile parse-requirements 学校格式要求.docx -o 规则草稿.json
```

排版铁律（必须遵守，完整说明见下文“排版铁律与参考资料”）：

- **只改格式，不改文字**：正文、标题、摘要、关键词、参考文献一律原样保留；唯一允许的文字变更是标题空格规范化（如“摘要”→“摘  要”）。
- **绝不硬编码样式/正文内容**：不同文档的 OOXML 样式 ID 不同，必须动态分析；不得凭空重建版式。
- **先预检，后生成**；交付时同时给出校验报告，并提醒用户自行修正错别字与内容问题。

### 4. 多引擎查重与 AIGC 预检

```bash
# 默认检测 PaperPass（公开库）与 AIGC；可同时指定多项
paperforge check 论文.docx --types paperpass,academic,aigc \
  --out-dir 检测报告 --json-stdout --fail-on-risk

# 加入自建库纵向比对（目录递归载入多篇库文件）
paperforge check 新论文.docx --types private,paperpass \
  --library-dir 往届论文库 --library-name "2026 届论文库" \
  --html 报告.html --pdf 报告.pdf --docx 报告.docx

# 直接检测一段文本
paperforge check --text "研究文本……" --types aigc --json-stdout

# 将已保存的结果 JSON 重新渲染为任意格式（--out-dir 会同时生成 HTML/MD/PDF/Word/JSON 与 _报告.docx）
paperforge report --result result.json --html 报告.html --md 报告.md --pdf 报告.pdf --docx 报告.docx
```

- `--types`：`paperpass`（公共库，CLI 默认离线 Mock，`--paperpass-live` 走真实上游，需配置 `PAPERFORGE_PAPERPASS_API_URL/TOKEN`，且售价不得低于 1.40 元/千字）、`academic`（OpenAlex / Crossref / Semantic Scholar 开放元数据预检）、`private`（自建库）、`aigc`（本地启发式 + 可选外部服务，`--no-external-aigc` 可禁用）。
- `--fail-on-risk`：检测达到风险阈值时设置非零退出码，便于 CI/批处理；`--json-stdout` 输出完整结构化结果。
- 报告定位与边界：PaperPass Mock 仅用于演示与验收；公开学术源和本地 AIGC 是**预检**，不等同于任何官方查重/AIGC 检测结论。CLI 离线模式不包含下单支付环节，支付与账号体系在平台形态中提供。

### 5. 自建库互查（离线）

```bash
# 纵向：单篇新论文对比库内多篇（直接输出报告文件）
paperforge library check --mode vertical 新论文.docx \
  --file 往届1.docx --file 往届2.pdf \
  --json 互查结果.json --html 互查报告.html --pdf 互查报告.pdf --docx 互查报告.docx

# 横向：同一批次多篇两两互查（至少 2 篇）
paperforge library check --mode horizontal 批次/*.docx --json 横向结果.json
```

### 6. 辅助改写

```bash
# 查看统计与改写建议（不写文件）
paperforge rewrite 论文.docx --mode balanced --dry-run

# Word 段落级改写：保留数字、文献引用 [1]、题注等结构
paperforge rewrite 论文.docx --mode deep -o 论文_改写.docx --report-json 改写报告.json

# 纯文本
paperforge rewrite --text "综上所述，……" --mode light -o 改写.txt
```

- `light` 轻度润色、`balanced` 平衡、`deep` 深度；改写结果中的数字、引用编号、专有名词受保护，报告会记录保护项与统计。
- 改写原文后必须由用户复核语义与引用准确性；不得把改写结果冒充“保证通过检测”。

## 平台形态：Web 工作台、HTTP API 与 SDK

```bash
# 启动 Web 工作台 + API（默认 http://127.0.0.1:8000）
paperforge serve --host 0.0.0.0 --port 8000 --data-dir ./var
```

- 首次启动自动建库并创建管理员（默认 `admin@paperforge.local` / `Admin@123456`，生产务必通过环境变量覆盖，`paperforge doctor` 会提示）。
- **Web 工作台页面**：`/#/preflight`（免费论文体检 2.0，免登录，Word 报告 + 本机修改前后对比）、`/#/refs`（参考文献工坊，免登录，Word 清单）、`/#/`（上传与检测）、`/#/records`（我的记录/订单）、`/#/pay/{orderNo}`（支付）、`/#/report/{taskId}`（双维度报告与下载）、`/#/library` 与 `/#/library/{id}`（班级/自建库：文档、批次互查、成员、套餐、设置）、`/#/rewrite`（文本/Word 改写）、`/#/profile` 或排版页（规则预检与排版）、`/#/privacy`（隐私说明）、`/#/admin`（后台）。
- **核心 API**（全部 JSON/FormData，鉴权使用 `Authorization: Bearer <token>`）：
  - 公共与认证：`GET /api/health`、`GET /api/pricing`、`GET /api/privacy`、`POST /api/preflight/upload`（公开论文体检 2.0，可选 `format=md|docx`）、`POST /api/tools/references` 与 `POST /api/tools/references/upload`（公开参考文献工坊，可选 `format=md|docx`）、`POST /api/auth/register`、`POST /api/auth/login`、`GET /api/auth/me`
  - 查重支付闭环：`POST /api/check/upload` → `POST /api/check/{task_id}/pay` 或 `POST /api/orders/{order_no}/pay`（`payMethod` 仅 `wechat` / `alipay`）→ `POST /api/orders/{order_no}/mock-pay`（演示）或 `POST /api/payments/{provider}/notify` 第三方回调 → `GET /api/check/{task_id}/report` → `GET /api/check/{task_id}/report/download?format=html|md|pdf|docx|json`
  - 自建库：`POST /api/libraries`、`POST /api/library/{id}/import`、`DELETE /api/library/{id}/documents/{doc_id}`、`POST /api/library/check`、`POST /api/library/{id}/package`、成员管理等完整接口
  - 改写/排版：`POST /api/rewrite`、`POST /api/rewrite/docx`、`POST /api/format`（生成/预检）、`GET /api/format/profiles`、`POST /api/format/profile/parse`
  - 后台：定价管理（低于限价 422）、上游配置（拒绝知网）、订单/退款、任务、自建库、规则、隐私开关/清理、投诉处理、审计日志
- **JS/TS SDK**：`sdk/paperforge-api.js` + `sdk/paperforge-api.d.ts`（UMD，浏览器 `window.PaperForge` 或 Node `require`，`npm test` 运行测试），方法覆盖论文体检（`preflight` / `preflightReportMarkdown` / `preflightReportDocx`）、参考文献工坊（`formatReferences` / `referencesFromFile`）、健康检查、价目、登录、上传检测、支付轮询、报告下载（含 `docx`）、自建库、改写、排版与后台；示例见 `sdk/README.md`。
- 接口字段、错误码与完整路由表见 `docs/API.md`；运行时 OpenAPI `/api/openapi.json` 与静态快照 `docs/openapi.json`；**网站接入**（Nginx、TypeScript 示例、支付回调、验收清单）见 `docs/INTEGRATION.md`；部署、HTTPS、备份恢复与上线安全清单见 `docs/DEPLOYMENT.md`。

## 排版铁律与参考资料

升级为 PaperForge 后仍严格遵守原 DXAT 排版 Skill 的核心约束：

1. **铁律：绝不修改用户的文字内容**（仅允许标题空格规范化；错别字/语法问题输出清单由用户自行修正）。
2. **铁律：样式 ID 因文档而异，必须动态分析**；样式定义字号不等于实际显示字号，以 run 级别实际值为准。
3. 以学校例文/模板为基底，在 OOXML 层面处理分节、页眉页脚、目录域、封面、页码、三线表等；优先使用 `paperforge format` 的规则引擎与预检。
4. **AI 率检查与优化建议**：使用 `paperforge check --types aigc` 或平台 AIGC 预检生成逐段风险；只给修改方向与建议，不擅自替用户重写正文；建议包括补充真实实验数据/本校特色表述、打破工整并列、减少模板化连接词、增加具体文献讨论与限定性表述。

完整旧版指引与 OOXML 参考资料已归档到 `references/`：

- [references/dxat-formatting-guide.md](references/dxat-formatting-guide.md)：原 DXAT 排版 Skill 全文（章节规范、封面、目录、页眉、页码、三线表、参考文献、AI 率诊断格式等）。
- [references/ooxml-reference.md](references/ooxml-reference.md)：动态样式分析脚本、OOXML 操作参考。
- [references/pitfalls-and-fixes.md](references/pitfalls-and-fixes.md)：实测踩坑与修复清单。
- `scripts/merge_thesis.py`：旧版辅助脚本，保留作兼容参考；新流程请优先使用 `paperforge` CLI。

内置规则文件：`paperforge/data/profiles/dxat.json`、`paperforge/data/profiles/generic.json`；规则 JSON 结构可用 `paperforge profile show dxat` 查看。

## 安全、隐私与合规边界

- 平台默认将上传文档在内存中解析，检测后不保留原文；数据库只存任务元数据、订单、摘要与报告片段；临时缓存有 TTL 与定时清理；支持后台隐私开关与数据清理（详见 `docs/PRIVACY_AND_COMPLIANCE.md`）。
- 普通用户检测**默认不会**自动进入任何自建库；只有用户显式勾选或管理员主动导入后才参与后续比对。
- 严禁对接知网/CNKI 等未授权上游；PaperPass 售价不得低于 1.40 元/千字；后台保存低于限价的定价会被拒绝。
- 仓库默认的支付、PaperPass、外部 AIGC/LLM 为 Mock/离线适配；如需接入真实 PaperPass / 公开学术源 / LLM 上游，由部署方自行申请账号并配置，配置方式见 `.env.example` 与 `docs/DEPLOYMENT.md`。**注意：本项目采用非商业使用许可 1.0——接入真实上游仅可用于个人学习、教学、科研与免费帮人等非商业场景，禁止向他人收费、售卖或提供付费代写/代做服务。**
- 安全披露与凭据处理见 `SECURITY.md`；验收标准逐条对照见 `docs/ACCEPTANCE.md`。