# 架构设计

## 1. 总览

PaperForge 采用“**纯函数核心引擎 + 平台服务层 + 零构建前端 SPA**”的三层结构，同一套核心同时被 CLI、HTTP API、Web 工作台、JS SDK 与 AI Skill 复用。默认单进程部署即可完整运行（FastAPI + 进程内任务线程 + SQLite + 内存 TTL 缓存）。

```text
┌──────────────────────────── 多形态入口 ────────────────────────────┐
│ AI Skill (SKILL.md) │ CLI (paperforge) │ Web SPA │ HTTP API │ JS SDK │
└───────────────┬──────────────────────────┬─────────────────────────┘
                │                          │
        ┌───────▼────────┐        ┌────────▼─────────────────────────┐
        │ 核心引擎（纯函数/无状态）│        │ 平台服务层（paperforge/platform）  │
        │ text / similarity /     │◄──────┤ app.py      FastAPI 路由/鉴权/CORS │
        │ academic / aigc /       │        │ services.py 任务/订单/计费/退款/库 │
        │ rewrite / profile /     │        │ database.py SQLAlchemy 模型        │
        │ report / formatting     │        │ cache.py    TTL 内存文本缓存       │
        └─────────────────────────┘        │ security.py 密码/令牌/密钥加密     │
                                           │ multipart.py 自研流式 multipart    │
                                           └───┬───────────────┬──────────────┘
                                               │               │
                                    ┌──────────▼──────┐  ┌─────▼──────────────┐
                                    │ providers       │  │ Web SPA（静态资源）  │
                                    │ paperpass /     │  │ paperforge/web/     │
                                    │ payments        │  │ 原生 JS + CSS       │
                                    └─────────────────┘  └────────────────────┘
```

## 2. 目录与模块职责

| 模块 | 职责 |
| --- | --- |
| `paperforge/text.py` | 文档解析（.docx/.pdf/.txt/.md，仅内存）、字数统计（中文字+英文词）、文件名脱敏、文本规范化与偏移映射、引用识别、摘录生成 |
| `paperforge/preflight.py` | 免费论文体检引擎（`preflight-2.0`）：模糊章节匹配、摘要/关键词/英文摘要与章节顺序、引用双向核对（`[n]` / 作者-年份 / GB/T 7714 / 首次引用顺序 / 重复文献 / 编号跳号 / 体例混用）、行文指标与口语化/套话/绝对化提示、占位符与图表标题引用检查；输出百分制评分、优先修改清单与 Markdown 报告；仅内存处理、不落库 |
| `paperforge/references.py` | 参考文献工坊引擎（`references-1.0`）：多格式编号拆分、GB/T 7714 常见格式整理、文献类型推断、缺项/重复（签名+DOI）/编号重复跳号混用检测、从 `[1]` 重编号与 Markdown 报告；支持从论文文档自动抽取「参考文献」章节；仅内存处理、不落库 |
| `paperforge/docx_style.py` / `preflight_docx.py` / `references_docx.py` | 「纸上书房」Word 导出公共样式与虚线/表格/页码域工具；论文体检 2.0 可编辑 Word 报告；参考文献工坊可编辑 Word 清单 |
| `paperforge/web/js/pages/refs.js` | 参考文献工坊公开页（粘贴/上传双入口、示例、统计卡、问题清单、逐条规范结果、仅看有提示过滤、复制与 Word/Markdown 下载、字段完整度与类型速查） |
| `paperforge/similarity.py` | 可解释相似度引擎：13 字符 n-gram 指纹 + 精确命中 + 区间合并 + 覆盖率；纵向 `against_library` 与横向 `horizontal_check`；输出带偏移/摘录的命中片段 |
| `paperforge/academic.py` | OpenAlex / Crossref / Semantic Scholar 并发检索（带缓存、超时、容错、逐源状态），只比对题录与摘要 |
| `paperforge/aigc.py` | 本地可解释启发式 2.0（`aigc-heuristic-2.0`：9 类信号 + Burstiness/词汇多样性/过渡词密度/段落均匀度/图表引用指标）+ 外部 AIGC 服务适配（失败显式回退）；输出疑似度、分级、信号、扩展 metrics 与建议 |
| `paperforge/rewrite.py` | 辅助改写：受保护片段占位（数字/单位/引用/引号/网址/英文术语/公式）→ 规则替换/句式调整 → 还原并校验保护片段；Word 段落改写保留格式并跳过标题/题注/目录/参考文献/表格/图片/公式/域 |
| `paperforge/profile.py` | 内置规则加载与深合并、自定义规则归一化与校验、从学校要求 Word 启发式解析规则并附证据 |
| `paperforge/formatting/formatter.py` | OOXML/docx 排版引擎：封面、摘要/目录/正文分节、页眉页脚、域代码目录、标题层级、正文、题注、三线表、页码格式；原文指纹完整性校验与预检报告 |
| `paperforge/report.py` | 摘要生成（查重/批量）、HTML/Markdown/PDF/Word(docx) 报告渲染（自包含样式、转义、免责声明、命中高亮 run、页脚域、AIGC 信号/建议）；`render_check_docx` 同时兼容 `check` 与 `library_batch` |
| `paperforge/providers/paperpass.py` | PaperPass 公共库代理协议：Mock 演示提供方 + 真实 HTTP 客户端（轮询、归一化、限价校验、拒绝知网） |
| `paperforge/providers/payments.py` | 支付网关抽象：Mock / 易支付 EPay / 微信支付 v3 Native / 支付宝当面付；下单、查单、退款、回调验签与事件归一化 |
| `paperforge/platform/app.py` | FastAPI 路由、认证依赖、限流、CORS、异常处理、静态资源与隐私页托管、后台管理接口 |
| `paperforge/platform/services.py` | 业务核心：建任务/报价/订单、检测流水线（线程池并行执行各检测项）、批量互查流水线、自动退款、班级套餐、排版/改写授权、投诉、上游配置、清理过期数据 |
| `paperforge/platform/database.py` | SQLAlchemy 2.0 模型与会话管理（默认 SQLite WAL），首次启动自动建表并写入内置规则/价目/隐私默认值/管理员 |
| `paperforge/platform/cache.py` | 进程内 TTL 缓存（线程安全），仅存放待支付/排队任务的内存态文本与批量文档；过期/完成/失败即删 |
| `paperforge/platform/security.py` | PBKDF2-SHA256 密码哈希、HMAC-SHA256 令牌、Fernet 敏感配置加密、掩码 |
| `paperforge/platform/multipart.py` | 无第三方依赖的 multipart/form-data 解析（限制总大小与文件大小） |
| `paperforge/cli.py` | `paperforge` 命令行（serve/doctor/check/library/rewrite/format/profile/report） |
| `paperforge/web/` | 零构建原生 SPA：hash 路由、`api.js` 封装、组件化 UI、学生端 11 个页面 + 管理后台 8 个标签页 |
| `sdk/paperforge-api.js` | 零依赖 UMD SDK（浏览器 + Node），覆盖全部公开/管理接口 |

## 3. 核心数据流

### 3.1 普通查重（上传 → 支付 → 报告）

1. `POST /api/check/upload`（multipart：`file` / `checkTypes` / `libraryId` / `addToLibrary`）
2. 在请求内存中解析文档（不落盘，不写日志），生成脱敏文件名；按后台价目表计算报价（3 项及以上应用组合折扣）。
3. 创建 `Task(status=pending_payment)` 与 `Order(status=pending)`；原文本（或自建库批量文档）写入 **TTL 内存缓存**（默认 300s），数据库只存元信息与摘要维度。
4. 用户选择支付方式：`POST /api/check/{taskId}/pay` 或 `POST /api/orders/{orderNo}/pay` → 返回 `order.meta`（`payUrl`/`qrText`/`payMethod`）；Mock 模式可调用 `/api/orders/{orderNo}/mock-pay` 或 `/api/payments/mock/page-confirm` 完成支付。
5. 支付回调 `/api/payments/{provider}/notify` 验签 → `PaymentEvent` 幂等记录 → 订单置 `paid` → 调度后台线程执行任务。
6. 流水线从缓存取出原文，线程池并行执行所选检测项（PaperPass / 公开学术源 / 自建库 / AIGC），单组件失败不影响其他组件；全部失败则标记 `failed` 并按失败项自动退款。
7. 结果 `full` 写入 `Task.result_full`，摘要写入 `Task.result_summary`；清除缓存原文。用户通过 `GET /api/check/{taskId}/report` 轮询，完成后解锁报告与 `html/md/pdf/json` 下载。
8. 失败项按订单项净额（组合折扣已分摊到每一项）自动退款；部分失败则 `partially_refunded`，剩余正常交付。

### 3.2 自建库批量互查

- 成员/角色：`owner`（创建者，可购套餐/删库/管理成员）、`manager`（可管理文档与成员）、`member`（可上传与互查）。
- 纵向查重：每篇上传文档分别与库内全部文档比对；空库返回 0% 并附说明。
- 横向互查：同一批次 2–50 篇两两比对，输出相似文档对、每篇最高/平均相似度、高亮片段。
- 计费：库内剩余套餐次数 ≥ 本次篇数时自动抵扣（0 元订单直接完成）；否则按篇生成订单；失败/过期自动退次数或退款。
- “主动入库”默认关闭；勾选后需对当前用户有权限的库，按内容 SHA-256 去重后存储全文。

### 3.3 辅助改写

- 文本：`POST /api/rewrite`（JSON：`text`/`mode`/`orderNo?`）。未支付时按预估字数创建改写订单并返回 **402 `payment_required`**；支付后携带相同原文与模式的 `orderNo` 再次提交，成功后标记订单已消费；原文/模式不一致返回 400 `rewrite_mismatch`（不消费）；已消费返回 409。
- Word：`POST /api/rewrite/docx`（multipart：`file`/`mode`/`orderNo?`），成功返回 `.docx` 附件，并在响应头 `X-PaperForge-Rewrite-Report`（URL 编码 JSON）返回改写统计；改写异常不消费订单。
- 改写订单 `purpose=rewrite`，`meta` 中保存文本哈希与模式用于恢复校验。

### 3.4 学校规则排版

- `GET /api/format/profiles`：内置规则 + 公开的自定义规则。
- `POST /api/format/profile/parse`：上传学校要求 `.docx`，返回解析出的 profile 与证据/提醒（不自动落库，需管理员复核后创建）。
- `POST /api/format`（multipart：`file`、`profileId` 或 `profileJson`、`metadata`、`options`、`dryRun`）：`dryRun=true` 返回预检报告 JSON；否则返回排版后的 `.docx` 附件。

## 4. 数据模型

| 表 | 关键字段 | 说明 |
| --- | --- | --- |
| `users` | id, email, name, password_hash, role, is_active | 邮箱唯一；role = user/admin |
| `libraries` | id, name, description, scope, owner_id, check_credits, version | 自建库与套餐剩余次数 |
| `library_members` | library_id, user_id, role | 唯一约束（库, 用户） |
| `library_documents` | library_id, title, content, char_count, content_hash, source, created_by | 仅主动入库文档保存全文；内容哈希去重 |
| `tasks` | id, user_id, kind(check/library_batch), mode, status, check_types, library_id, file_name_masked, word_count, document_count, result_summary, result_full, error_message | status：pending_payment/queued/running/completed/failed/expired/cancelled |
| `orders` | order_no, user_id, task_id, library_id, purpose(check/library_batch/rewrite/class_package), status, amount_cents, refunded_cents, items, quote, meta, description | status：pending/paid/completed/failed/partially_refunded/refunded/cancelled；金额均以“分”存储 |
| `payment_events` | provider, event_id, order_no, payload | 唯一事件 ID 保证回调幂等 |
| `pricing_config` | 各检测项单价（分）、paperpass_floor_cents=140、combo_discount_percent、class_package_price_cents | 单行配置 |
| `upstream_config` | paperpass_mode/url/token_enc/callback_secret_enc, zhuque_* | 密钥 Fernet 加密存储 |
| `privacy_settings` | text_ttl_seconds, allow_user_add_to_library, report_retention_days | 单行配置 |
| `school_profiles` | id, builtin_key, name, school, description, profile_json, source, is_public, created_by | 内置规则不可删除；用户公开规则可被选择 |
| `complaints` | user_id, order_no, contact, content, status, handling_note | status：open/resolved |
| `audit_logs` | actor_id, action, target_type, target_id, detail_json | 管理端关键操作审计（价格/退款/配置/隐私/规则/任务重试等） |

金额统一以“分”为整数单位；时间存 UTC naive，序列化为带 `Z` 的 ISO8601。

## 5. 队列、缓存与一致性

- **任务调度**：进程内 `ThreadPoolExecutor` 队列 + `Task.status` 状态机；`run_task` 以 `queued → running` 条件更新保证幂等，重试仅允许 `failed/expired` 且缓存原文仍存在。
- **TTL 缓存**：`TTLCache` 只存内存；后台周期清理线程（`cleanup_expired`）清理过期原文、过期待支付任务并自动取消/退款，回收因进程中断遗留在 `queued` 的任务。
- **幂等与一致性**：订单状态迁移在数据库事务中完成；退款受 `refunded_cents` 约束防止超额；支付回调以 `(provider, event_id)` 唯一键去重；套餐次数在事务内扣减/退回。
- **单进程假设**：缓存与任务线程为进程内资源，生产请保持 **单 worker**（`paperforge serve` 与 Docker 默认）。若需多实例水平扩展，应将 TTL 缓存替换为 Redis、任务执行替换为外部队列（如 Celery/RQ/ARQ），其余核心引擎与路由层无需改动。

## 6. 隐私设计落点

1. 解析只在 `text.parse_document(bytes)` 内存中进行，不写临时文件。
2. 平台数据库无“原文字段”：`tasks` 仅存元信息、摘要与命中片段；批量任务同样仅缓存原文，完成后清除。
3. 报告保存的 `fragments[].excerpt` 仅为命中片段摘录（约 260 字以内上下文），不是全文。
4. 自建库文档全文只在用户主动导入/勾选入库时写入 `library_documents.content`，仅用于该库授权成员互查；列表接口不返回 content。
5. 删除任务会同时删除任务、关联报告与缓存；管理员可清理过期缓存；报告保留天数由后台配置，过期后读取不再返回完整报告。
6. 日志与错误信息脱敏：异常统一转为用户可读短消息，不拼接正文、令牌、密钥或上游原始响应。

## 7. 前端架构

- `index.html` 加载 `/assets/js/app.js`（原生 ES Module）。
- `router.js`：hash 路由 + query 解析（`#/pay/{orderNo}`、`#/report/{taskId}`、`#/library/{id}?tab=...` 等），`/privacy` 路径兼容。
- `store.js`：全局状态（当前用户、价目、隐私配置、公开规则）。
- `api.js`：统一 `fetch` 封装、Bearer Token（localStorage `pf_token`）、401 统一派发 `pf:unauthorized`、multipart 提交与文件下载。
- `ui.js`：toast、openModal/confirmDialog（支持异步 onClick、busy 防重复、Esc/遮罩关闭、错误提示）、emptyState/loadingBox/errorBox 等。
- 学生端页面：`home` `pay` `report` `records` `libraries` `library` `rewrite` `format` `privacy`；认证：`login`；管理端：`admin`。
- 样式全部手写 CSS（`styles.css`），无构建链路与外部 CDN 依赖，离线内网可直接部署。

## 8. 扩展路线

- 将 `TTLCache` 抽象为接口并增加 Redis 实现；将任务调度改为外部队列即可多实例部署。
- 数据库已兼容 SQLAlchemy 2.0 方言（PostgreSQL/MySQL），安装对应可选依赖并配置 `PAPERFORGE_DATABASE_URL` 即可（生产建议配合 Alembic 迁移）。
- 新检测项：在 `CHECK_ORDER` / `CHECK_LABELS`、`services._run_check_pipeline` 与前端 `CHECK_TYPES` 中注册即可复用计费、退款与报告框架。