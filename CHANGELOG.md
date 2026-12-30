# 变更日志

本文件记录 PaperForge 论文工坊的重要变更。

## [1.3.0] - 2026-12-30

免费入口与全形态打通版本：在 v1.2「纸上书房」界面基础上新增免登录、不落盘的「免费论文体检」，把普通学生从「不知道从哪查」自然引到排版、改写与四维检测。

### 新增

- **免费论文体检（`paperforge preflight`）**：新增 `paperforge/preflight.py`（引擎 `preflight-1.0`），对 `.docx / .pdf / .txt / .md` 在内存中完成四维自检——结构 40 分（10 类常见章节、Word 样式 / Markdown / 启发式大纲）、引用 25 分（`[n]` 编号区间展开、作者-年份、正文↔文献双向核对、GB/T 7714 类型标识与年份）、行文 20 分（段落/句长、长句、重复段、标题层级）、学术规范 15 分（占位符、空括号、重复粘贴）；输出百分制总分、等级、四维分数条、优先修改清单（带 `severity / priority / ctaHref`）、完整 JSON 与 Markdown 报告。
- **公开接口**：`POST /api/preflight/upload`（multipart `file`；可选 `format=md` 直接下载 Markdown），仅内存解析、不建任务、不落库、无需登录；错误码 `file_required / document_parse_error / file_too_large`。
- **CLI**：`paperforge preflight <file> [--json out.json] [--md out.md] [--json-stdout] [--no-disclaimer]`，本地离线可用。
- **SDK 1.3.0**：新增 `preflight(file)`、`preflightReportMarkdown(file)`（公开接口，无需令牌）与 `PreflightReport` 等 TypeScript 类型、Node 测试（SDK 共 5 项）。
- **Web `/#/preflight`**：沿用「纸上书房」设计系统，新增拖拽上传、隐私提示、三步说明；结果页含分数环、四维分数条、优先修改清单、章节结构网格与缺失提示、可展开大纲、引用统计与编号芯片、行文指标、学术规范 checklist、下一步卡片、复制/下载 Markdown/重新体检；所有后端文本经 `esc()` 转义。
- **入口与导航**：侧边栏工作台首位新增「论文体检」与「免费」标签；移动端底部 tabbar 从 4 项调整为 5 项（体检 / 检测 / 排版 / 改写 / 记录）；首页头部新增「先做一次免费论文体检」赭石按钮与说明，右侧工具列表与底部工具带新增免费体检入口（4 列响应式）；隐私说明页补充体检文件不落库说明。
- **文档与测试**：新增 `docs/PREFLIGHT.md`、`tests/test_preflight.py`（6 项）与 Web 公开入口契约断言；更新 `README.md`、`SKILL.md`、`docs/API.md`、`docs/INTEGRATION.md`、`docs/ARCHITECTURE.md`、`docs/ACCEPTANCE.md`、`docs/PRIVACY_AND_COMPLIANCE.md`、`docs/openapi.json`（51 条路径、版本 1.3.0）与 SDK 文档；更新全部界面实拍与横幅（v1.3 整合界面）。

### 修复

- 移动端首页工作台：修复 `.rail` 在窄屏沿用 `align-items: start` 与 `1fr` 网格最小尺寸导致右侧溢出 8px 的问题，改为 `minmax(0, 1fr)` + `align-items: stretch`。
- 首页右侧工具行「免费论文体检」去掉与标题重复的「免费」徽标，改为「免登录」。

### 验证

- `python -m pytest tests -q`：**78 passed**（remote v1.2 基线 71 项 + `tests/test_preflight.py` 6 项 + Web 体检入口契约 1 项）。
- `node --test sdk/paperforge-api.test.mjs`：**5 passed**；`node --test web-engine/test/engine.test.mjs`：**19 passed**。
- 真实 Chromium 验证：论文体检空态/上传/结果页、首页、登录、排版、改写、自建库、记录、管理后台、隐私页均无 console/page error、无 ≥400 API；1440 桌面、390 手机视口无横向溢出；桌面与移动端视觉检查通过。

## [1.2.0] - 2026-12-30

「纸上书房 / Academic Atelier」界面与可用性大版本：全站重做视觉与排版，重写检测工作台、检测报告与学校规则排版三条主链路，修复首页上传阻断缺陷，并新增前端主链路契约测试。

### 新增

- **纸上书房学术设计系统（`paperforge/web/styles.css` 全量重写）**：暖纸底 `#f4f1e8` + 纸张白 `#fffdf8`、松墨绿 `#23564f`、赭石 `#c0643b`；衬线标题 + 无衬线正文、细边框低阴影、点阵纸纹；浅色纸感侧栏 + `PF` 印章 Logo + 隐私信任卡；移动端底部 4 项 tabbar 与抽屉导航；无外部字体与 CDN，`index.html` 改用相对路径 `./assets/...`、新 favicon/theme-color/描述。
- **首页三步工作台（`home.js` 重写）**：拖拽/点击上传（`.docx/.pdf/.txt/.md` ≤30MB，TXT/MD 本地估字数）→ 版本与检测项（标准版默认；PaperPass 标注「高级版专享 · 接通上游后开售」并在高级版不可售时禁用；快捷预设；自建库选择与「默认不入库」主动勾选）→ 核对方案提交；右侧固定栏实时估算费用、工具入口、价目速览与最近检测；底部工具瓷砖与使用边界说明。
- **去 AI 味品牌页（`login.js` / `layout.js`）**：书封式深松绿登录页与学术化文案；侧栏导航分组、信任卡、手机 tabbar 与账号弹窗。
- **检测报告页（`report.js` 重写）**：conic 仪表盘展示最高相似度与 AIGC 疑似度、动态结论与优先项 pills、锚点目录、高/中/低风险图例；每个检测项含编号、状态 badge、提供商状态、来源表、命中片段高亮与免责声明；AIGC 指标 chips、可解释信号表、高风险段落与改写建议；新增「只看需要复核的片段 / 只看高风险段落」客户端过滤；**导出 Word 作为主按钮**并列 PDF / HTML / Markdown / JSON。
- **学校规则排版页（`format.js` 重写）**：四步向导 + 右侧 sticky 规则预览（A4 页边距示意图、字体字号行距、正文样张、自动处理清单与提醒）；可折叠的学校要求 Word 解析区与解析证据表；8 个可选封面/页眉字段；三线表选项；「生成排版稿并下载 Word」与「先做排版预检（不下载）」；报告区展示统计、6 项校验、分节表、内容完整性校验与提醒。
- **其他页面**：我的记录、自建库列表、辅助改写增加编辑式页头与统一卡片；自建库详情 hero 统计 4 列（移动 2 列）自适应。
- **新增测试**：`tests/test_web_workbench_contract.py`（5 项）守住相对路径/无外部 CDN、首页上传携带 `tier` 与版本门控、报告 Word 优先导出与复核过滤、排版解析/预检/Word 输出链路；全量 pytest 增至 71 项。
- README 与 `docs/assets/` 界面实拍、横幅、简介全部按 v1.2 界面重做（新增报告页、登录页、移动端截图）；版本号统一升至 `1.2.0`（包、SDK、OpenAPI 快照、Docker 镜像标签），仓库链接更新为 `schvinkk/kk-paperforge`。

### 修复

- **首页上传被后端 422 拒绝**：旧版上传 FormData 不发送 `tier`，服务端按 `standard` 处理，而旧首页默认勾选仅高级版可用的 PaperPass，提交必然触发 `tier_not_allowed`。现上传显式发送 `tier`，默认标准版，PaperPass 在不可售/非高级版时禁用并解释原因；高级版仅在 `live=true` 时可选。
- 检测报告移除与总览重复的「综合风险」指标卡，保留四个组件指标卡；AIGC 演示模式提示仅在真正选中 PaperPass 时显示。
- 修复登录页返回按钮与 eyebrow 行内排布、自建库详情统计列在窄屏挤压。
- 重新生成 `docs/openapi.json`，修复 `test_openapi_snapshot_matches_runtime_app` 过期快照失败。

## [1.1.1] - 2026-12-30

稳定性与界面修复版本：解决桌面端主内容区空白、刷新后登录态丢失两个阻断性问题，并统一分层计费口径。

### 修复

- **桌面端主内容区空白**：`.nav-mask` 仅在移动端媒体查询中定义，桌面端成为 CSS Grid 的第二个普通子项，把 `.main-wrap` 挤到第二行并导致内容区错位。现默认 `display:none`，仅在移动端抽屉导航时显示。
- **刷新后登录态丢失**：`renderRoute()` 原来只在内存中已有 `state.user` 时才请求 `/api/auth/me`，硬刷新后受保护页面（我的记录 / 自建库 / 辅助改写 / 学校规则排版 / 管理后台）全部被重定向登录页。现启动时凭 token 恢复用户会话。
- **顶栏用户信息换行**：修复用户名与角色在同一行显示成“平台管理员平台管理员”的排版问题。
- **standard 分层毛利口径**：`upstream_cost_cents`、`margin`、`margin_summary` 按 `tier` 区分，standard 档本地查重 / AIGC 引擎不计第三方成本，修复 `test_margin_standard_is_pure_profit`。
- **premium 档测试可注入**：`premium_is_live()` 识别测试/二次开发注入的 `paperpass_override`，生产环境未配置上游时仍拒绝售卖 premium。
- 同步 `docs/openapi.json`、版本号（1.1.1）与 SDK 资产。
- 固定 `fastapi==0.116.0`：新版 FastAPI 会改变自动生成的 422 校验错误 Schema，导致 OpenAPI 契约快照在 CI 全新安装环境中漂移；固定版本保证任意环境构建结果一致。

### 新增（版本分层与浏览器端引擎）

- **版本分层（standard / premium）**：新增 `paperforge/tiers.py`（`TIER_META` / `sku_catalog()` / `bundles()` / `tier_catalog()` / `disallowed_items()` / `premium_on_sale()` / `upstream_cost_cents()` / `margin()` / `margin_summary()`）。`GET /api/pricing` 返回 `tiers` 块；`POST /api/check/upload` 新增 `tier` 字段（跨档检测项 `422 tier_not_allowed`，上游未接通 `403 premium_not_on_sale`）；订单 `meta.tier` 与报价 `tier` 落库/回显。测试 `tests/test_tiers.py`。
- **浏览器 / 边缘端引擎 `web-engine/`**（零依赖 ESM，浏览器 / Node.js / Cloudflare Worker 同构）：`text.js`（规范化 + 回原文索引映射、Word 口径字数、摘录、引用率、文件名脱敏、多编码解码）、`similarity.js`（k=13 字符 n-gram 指纹 + 区间合并 + 覆盖率；自建库纵向互查、批次横向互查）、`aigc.js`（本地可解释启发式 2.0 九类信号，与 Python 版同口径）、`rewrite.js`（light / balanced / deep 规则改写，保护引号、引用标注、数字带单位、网址邮箱、英文术语与公式）、`docx.js`（`.docx` 正文提取含压缩炸弹防护 + 最小 `.docx` 生成）、`index.js`（`runCheck` 一次跑完）。用途：网站不部署 Python 后端也能做查重预检；原文在浏览器本地处理不出本机。测试 `node --test web-engine/test/engine.test.mjs`（17 项）。

## [1.1.0] - 2026-12-29

细节打磨与安全加固版本：仓库更名为 **`schvinkk/paperforge`**，新增可编辑 Word 报告、AIGC 启发式 2.0、上传安全加固、TypeScript 类型声明与 OpenAPI 资产，并补齐网站接入文档。

### 新增

- **Word 报告导出**：`paperforge/report.py` 新增 `render_check_docx(task, full)`（python-docx），输出封面标题、指标表、来源表、命中片段高亮、AIGC 信号表/高风险段落/建议、免责声明、页脚 `PAGE / NUMPAGES` 域；同时兼容单任务检测与 `library_batch`。全形态可用：Web 报告页下载栏新增 Word 按钮；`GET /api/check/{task_id}/report/download?format=docx`（非法格式仍 400 `invalid_format`）；CLI `check --docx`、`--out-dir` 自动生成 `_报告.docx`、`report --docx`；SDK `downloadReport(taskId, 'docx')`。
- **上传安全加固**：`paperforge/text.py` 校验文件魔数与内部结构，docx 限制 ZIP 条目数（≤512）、总解压体积（≤200MB）、大条目压缩比（>120，防压缩炸弹）并要求 `[Content_Types].xml`；lxml 安全解析器禁用实体/DTD/网络/恢复模式（防 XXE 与超大实体）；文本文件支持 UTF-16 BOM 并拒绝 NUL 二进制伪装；损坏/加密 PDF 给出明确错误。
- **AIGC 启发式 2.0（`aigc-heuristic-2.0`）**：新增过渡/连接词密度、Burstiness（句长方差）、长句比例、词汇多样性（汉字 bigram 去重率）、段落长度均匀度、图表/引用标记等特征；新增 4 个信号（`connector_density`、`burstiness`、`lexical_diversity`、`paragraph_uniformity`）并扩展 `metrics`（`engineVersion`、`burstiness`、`longSentenceRatio`、`lexicalDiversity`、`connectorDensityPer100`、`figureTableRefs`、`citationMarkers` 等）；报告页展示特征 chips，逐段分析附 features。
- **SDK 与接口资产**： `sdk/paperforge-api.d.ts`（完整 TypeScript 类型声明）与 `sdk/package.json`（`npm test`）；`docs/openapi.json` 静态快照（50 paths / 60 operations）并新增契约测试确保与运行时一致、operationId 唯一、版本同步；修复 `/api/payments/{provider}/notify` GET/POST 操作 ID 重复问题（拆分为 `payment_notify_get` / `payment_notify_post`）。
- **网站接入文档**：`docs/INTEGRATION.md`（部署拓扑、Nginx 片段、10 分钟接入流程、TypeScript 示例、支付回调、常见坑、验收清单），供网站前端/后端/AI 直接按文档集成。
- **测试**：新增 `tests/test_report_docx_and_security.py`（4 项：docx 报告结构、UTF-16、二进制/伪文件拒绝、压缩炸弹与坏 PDF 等）与 `tests/test_docs_contract.py`（2 项：OpenAPI 快照与运行时一致性、版本与 SDK 资产同步）；全量 pytest 增至 59 项，SDK Node 测试 4 项。

### 变更

- 仓库由 `schvinkk/dianxida-paper--skill` 更名为 **`schvinkk/paperforge`**（GitHub 旧链接 301 重定向）；`pyproject.toml` 项目 URL、README 克隆地址与 CI badge 同步更新。
- 版本号同步至 `1.1.0`（`paperforge/__init__.py`、`sdk/package.json`、`sdk/paperforge-api.js`、`docs/openapi.json`、`docker-compose.yml` 镜像标签）。
- 文档同步 Word 报告、AIGC 2.0 字段、上传安全边界与新仓库地址。

### 修复

- 修复 OpenAPI 中支付回调 GET/POST 操作 ID 重复问题（此前导致客户端/SDK 生成器命名冲突）。
- 修复 API 文档与实际路径不一致（Swagger UI 为 `/api/docs`，运行时 OpenAPI 为 `/api/openapi.json`）；修正 `payMethod` 仅支持 `wechat` / `alipay` 的示例。

### 已知限制

- 真实 PaperPass / 微信 / 支付宝 / 易支付 / 外部 AIGC / LLM 凭据未随仓库提供，仅以 Mock/离线协议测试验证；上线前需自行配置并小额联调。
- 微信 Native 未集成二维码图片渲染库，订单页提供支付文案/链接复制降级。
- 单进程任务队列与内存 TTL 缓存，默认单 worker；多实例横向扩展需共享缓存与外部队列。
- 未内置 Alembic 迁移；首次启动自动建表，跨版本升级前请备份。

## [1.0.0] - 2026-12-28

首个可商用形态大版本：由「滇西应用技术大学毕业论文排版 Skill」深度重做为 **PaperForge 论文工坊**，一个仓库提供 AI Skill / CLI / Web SPA / HTTP API / JavaScript SDK 五种形态，补齐论文查重、自建库互查、AIGC 预检、辅助改写、规则排版与计费后台全链路。

### 新增

- **核心引擎**
  - `paperforge/text.py`：.docx/.pdf/.txt/.md 内存解析、字数统计、文件名脱敏、文本规范化与偏移映射。
  - `paperforge/similarity.py`：可解释字符 n-gram 指纹引擎，支持自建库纵向查重与同批次横向互查、命中片段高亮。
  - `paperforge/academic.py`：OpenAlex / Crossref / Semantic Scholar 公开学术源并发预检（仅题录/摘要，逐源状态与降级）。
  - `paperforge/aigc.py`：本地可解释启发式 AIGC 疑似度 + 可选外部服务（失败显式回退）。
  - `paperforge/rewrite.py`：文本/Word 辅助改写（三档模式，保护数字/引用/专有名词/公式，跳过标题题注目录参考文献表格图片）。
  - `paperforge/profile.py`：内置 `dxat`/`generic` 规则、自定义规则归一化、从学校格式要求 Word 启发式解析规则并附证据。
  - `paperforge/formatting/formatter.py`：通用论文排版引擎（封面、分节、页眉页脚、域代码目录、页码格式、三线表、题注），输出 8 项校验报告并做原文指纹完整性校验。
  - `paperforge/report.py`：查重/批量互查摘要与 HTML / Markdown / PDF 报告（自包含样式、手动高亮、免责声明）。
- **平台服务**
  - FastAPI 应用（`paperforge/platform/app.py`）：认证（PBKDF2 + HMAC 令牌）、登录限流、CORS、静态 SPA 托管、全量公开/用户/管理接口。
  - 数据模型（`database.py`）：users/libraries/library_members/library_documents/tasks/orders/payment_events/pricing_config/upstream_config/privacy_settings/school_profiles/complaints/audit_logs。
  - 任务、订单、计费、退款（`services.py`）：按千字/按篇/组合折扣/班级套餐（50 次）、失败按项自动退款、全失败/过期退款、后台全额/部分退款、套餐次数退回、任务重试、TTL 缓存与过期清理、审计日志。
  - 支付网关（`providers/payments.py`）：Mock、易支付 EPay、微信支付 v3 Native、支付宝当面付，统一下单/查单/退款/回调验签与幂等事件。
  - PaperPass 公共库代理（`providers/paperpass.py`）：Mock 演示提供方 + 真实 HTTP 客户端（submit/query/report/balance、结果归一化、限价校验、拒绝知网）。
  - 预算外补充：`GET /api/pricing` 公开价目、支付跳转路由 `/pay/wechat|alipay/{orderNo}`、`POST /api/rewrite/docx`（响应头 `X-PaperForge-Rewrite-Report`）、`order.meta` 持久化、CORS 暴露改写报告头。
- **Web 工作台（零构建原生 SPA）**
  - 学生端：上传检测（类型选择/实时预估/隐私提示）、支付页（Mock/微信/支付宝/易支付）、双/四维报告与 4 格式下载、我的记录/订单/删除、自建库列表与详情（文档/批量纵横互查/成员/套餐/设置）、辅助改写（文本/Word）、学校规则排版（规则解析/预检/生成）、隐私说明与投诉、登录注册。
  - 管理后台 8 标签页：运营总览、价格与限价提醒、订单与退款、检测任务重试、排版规则 CRUD、上游配置与连通性测试、隐私开关与清理、投诉/用户/自建库（含“管理文档”入口）/审计。
  - 自研 UI 组件：toast、modal/confirmDialog（异步动作、防重复、Esc/遮罩关闭）、空/加载/错误态、表单 Enter 提交兼容。
- **CLI（`paperforge`）**：`serve` `doctor` `check` `library check` `rewrite` `format` `profile list|show|validate|parse-requirements` `report`，支持离线导出 HTML/MD/PDF/JSON。
- **JavaScript SDK**：零依赖 UMD（浏览器 `PaperForge` / Node `require`），覆盖认证、检测、支付、报告下载、改写、排版、自建库、投诉与后台接口；含 Node 测试。
- **AI Agent Skill**：重写根 `SKILL.md` 并打包 `paperforge-skill.zip`；原 DXAT 排版指南与 OOXML 资料移入 `references/` 保留。
- **打包与部署**：`pyproject.toml`（console script `paperforge`、内置规则与 Web 资源打包）、`Dockerfile`（非 root、健康检查）、`docker-compose.yml`、`.env.example`、GitHub Actions CI（Python 3.10–3.12 pytest、Node SDK 测试、wheel/sdist 构建校验）。
- **文档**：README、ARCHITECTURE、API、DEPLOYMENT、ACCEPTANCE、PRIVACY_AND_COMPLIANCE、LICENSES、SECURITY、SDK README、CHANGELOG。
- **测试**：平台/K 线测试 44 项 + CLI 测试 8 项 + 验收 5/6 专项（默认不入库/管理员导入后参与互查）1 项（共 53 项 pytest）+ SDK 4 项 Node 测试；另完成本地 jsdom + 真实 ASGI 的 9 场景 Web 端到端验证。

### 变更 / 重构

- 项目定位从单一学校排版 Skill 升级为多形态论文工坊；`paperforge format` 成为推荐排版入口，旧脚本 `scripts/merge_thesis.py` 保留兼容参考。
- 报告统一包含标准免责声明（自查参考、PaperPass 口径、公开源局限、自建库范围、AIGC 估算），不接入知网。
- 所有接口鉴权（公开接口除外）；文件上传做类型/大小限制与内存解析；未支付时报告仅返回摘要及支付引导。

### 修复

- 修复弹窗内表单按 Enter 原生提交导致页面刷新的问题（自建库创建/详情与管理后台规则等）。
- 修复 `/privacy` 路径在无 hash 时的路由解析，保证公开隐私页直达。
- 修复管理后台缺失模板样式与若干 UI 组件回调/清理问题。
- 修复改写 Word 订单在原文/模式不匹配或改写失败时误消费/误扣问题（校验通过后才消费；失败不消费）。

### 已知限制

- 真实 PaperPass / 微信 / 支付宝 / 易支付 / 外部 AIGC / LLM 凭据未随仓库提供，仅以 Mock/离线协议测试验证；上线前需自行配置并小额联调。
- 微信 Native 未集成二维码图片渲染库，订单页提供支付文案/链接复制降级。
- 单进程任务队列与内存 TTL 缓存，默认单 worker；多实例横向扩展需共享缓存与外部队列。
- 未内置 Alembic 迁移；首次启动自动建表，跨版本升级前请备份。