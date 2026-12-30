# HTTP API 契约

- 基础路径：`http://<host>:<port>`；交互式文档（Swagger UI）：`/api/docs`；运行时 OpenAPI JSON：`/api/openapi.json`；随仓库发布的静态快照：[`docs/openapi.json`](openapi.json)（可直接导入 Postman / Apifox / OpenAPI Generator；契约测试保证与运行时一致）。
- 认证：除公开接口外均需请求头 `Authorization: Bearer <token>`（登录/注册返回）。
- 请求/响应：JSON 为 UTF-8；文件上传使用 `multipart/form-data`（字段名见各接口）。
- 错误统一格式：`{"detail": "用户可读错误信息", "code": "machine_code"}`（Pydantic 校验错误为 FastAPI 标准 422 结构）。
- 金额字段：`*Cents` 为整数“分”，`*Yuan`/`estimatedPrice` 为元（保留 2 位小数）。
- CORS：响应头已暴露 `X-PaperForge-Rewrite-Report`；`PAPERFORGE_CORS_ORIGINS` 可限制来源。

## 1. 公共与认证

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查（服务名、版本、当前模式等非敏感信息） |
| GET | `/api/privacy` | 公开隐私说明与合规参数（不返回后台敏感字段） |
| GET | `/api/pricing` | 公开价目表：`items[]`（key/label/unit/unitPriceCents/unitPriceYuan/note）、`comboDiscountPercent`、`comboMinItems`、`classPackagePriceCents/Yuan`、`classPackageCredits`、`currency` |
| POST | `/api/preflight/upload` | **公开**：免费论文体检 2.0（引擎 `preflight-2.0`）。multipart `file`（.docx/.pdf/.txt/.md）+ 可选 `format=json\|md\|markdown\|docx`；仅内存解析、不建任务、不落库；默认返回 `PreflightReport`（`score/grade/dimensions/structure/citations/writing/compliance/actions/markdown`，含摘要/关键词、结构问题、重复文献、编号跳号、口语化提示与图表标题）；`format=docx` 返回可编辑 Word 报告 `paperforge-preflight-report.docx`；错误码 `file_required / document_parse_error / file_too_large / invalid_format` |
| POST | `/api/tools/references` | **公开**：参考文献工坊（引擎 `references-1.0`）。JSON `{text, format?: json\|md\|markdown\|docx}`；按 GB/T 7714 常见格式整理、补全类型标识、检测重复/缺项/编号问题并从 `[1]` 重编号；错误码 `text_required / text_too_long`（`format=docx` 返回 `paperforge-references.docx`） |
| POST | `/api/tools/references/upload` | **公开**：上传整篇论文或文献文件（`multipart`：`file` 或 `text` 二选一，可选 `format`）；自动抽取「参考文献」章节并整理；错误码 `file_required / empty_file / file_too_large / document_parse_error / text_too_long`；返回 `ReferencesReport`（`stats/entries/duplicates/numberingIssues/issues/formattedText/markdown`） |
| POST | `/api/auth/register` | 注册：`{email, password, name?}`，密码 8–128 位；返回 `{token, user}` |
| POST | `/api/auth/login` | 登录：`{email, password}`；返回 `{token, user}`；每 IP 限流（默认 20 次/分钟） |
| GET | `/api/auth/me` | 当前用户信息 |

```bash
curl -s http://127.0.0.1:8000/api/pricing
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/api/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"admin@paperforge.local","password":"Admin@123456"}' | python -c 'import sys,json;print(json.load(sys.stdin)["token"])')

# 免费论文体检（无需令牌；加 -F "format=md" 直接下载 Markdown 报告，或 format=docx 下载可编辑 Word 报告）
curl -s -X POST http://127.0.0.1:8000/api/preflight/upload -F "file=@我的论文.docx"
curl -s -X POST http://127.0.0.1:8000/api/preflight/upload -F "file=@我的论文.docx" -F "format=docx" -o paperforge-preflight-report.docx

# 参考文献工坊（无需令牌）：粘贴文本或上传论文文件，format=docx 直接下载规范化 Word 清单
curl -s -X POST http://127.0.0.1:8000/api/tools/references -H 'Content-Type: application/json' \
  -d '{"text":"[1] 王明. 农村物流基础设施对农产品上行的影响. 农业经济问题, 2021, 43(5): 88-96.","format":"json"}'
curl -s -X POST http://127.0.0.1:8000/api/tools/references/upload -F "file=@我的论文.docx" -F "format=docx" -o paperforge-references.docx
```

> 论文体检的评分口径、报告字段与隐私边界见 [`PREFLIGHT.md`](PREFLIGHT.md)；参考文献工坊的识别规则、报告字段与边界见 [`REFERENCES.md`](REFERENCES.md)。

## 2. 查重检测与报告

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/check/upload` | multipart：`file`（.docx/.pdf/.txt/.md，≤30MB，按文件魔数/结构校验并防护伪装格式与压缩炸弹）、`checkTypes`（逗号分隔：paperpass,academic,private,aigc）、`libraryId?`、`addToLibrary?`。返回 `taskId, orderNo, quote, estimatedPriceCents, wordCount, maskedFileName, requiresPayment, order...` |
| POST | `/api/check/{taskId}/pay` | 对任务待支付订单向任务所属用户发起支付：`{payMethod}`（仅 `wechat` / `alipay`；Mock 网关下同样传两者之一，随后用 `mock-pay` 或演示收银台确认）；等同 `/api/orders/{orderNo}/pay` |
| GET | `/api/check/{taskId}/report` | 报告载荷：`taskId, kind, reportStatus(queued/running/completed/failed/expired), paid, report, summary, order, checkTypes, wordCount, message...` |
| GET | `/api/check/{taskId}/report/download?format=html\|md\|pdf\|docx\|json` | 下载报告附件，支持 `html / md / pdf / docx / json`（`docx` 为可编辑 Word 报告，含高亮片段、指标表与页脚页码）；未支付 402，未完成 409，非法格式 400 `invalid_format` |
| DELETE | `/api/check/{taskId}` | 删除任务与报告（不可恢复） |
| GET | `/api/tasks?limit=50` | 我的检测任务列表（`items`） |
| GET | `/api/orders?limit=50` | 我的订单列表（`items`） |
| GET | `/api/orders/{orderNo}` | 订单详情：`{order, task}` |
| POST | `/api/orders/{orderNo}/pay` | 发起支付：`{payMethod}`（仅 `wechat` 或 `alipay`）；返回支付参数（`payUrl/qrText/meta` 等，持久化进 `order.meta`） |
| POST | `/api/orders/{orderNo}/mock-pay` | 仅 Mock 网关：模拟支付成功并调度任务/激活套餐/改写订单 |
| POST | `/api/orders/{orderNo}/...` | 支付回调统一为 `/api/payments/{provider}/notify`（GET/POST，验签 + 幂等） |

上传示例：

```bash
curl -s -X POST http://127.0.0.1:8000/api/check/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@我的论文.docx" -F "checkTypes=paperpass,academic,aigc"
```

说明：
- 未选择支付即创建的任务状态为 `pending_payment`，原文保存在 TTL 缓存（默认 300s）；超时后自动取消并按需退款。
- 检测流水线单组件失败会按项自动退款并在报告/任务中标注；全部失败任务 `failed` 并全额退款。
- 演示模式 `paperpass` 的 `providerMode="mock"` 且 `providerModeLabel` 明确标注“演示模式（非真实 PaperPass）”。
- `aigc` 预检结果（`provider=local_heuristic`）包含 `engineVersion="aigc-heuristic-2.0"`、`signals[]`（模板化、过渡词密度、句长均匀度、Burstiness、词汇丰富度、段落均匀度、对举套式、证据密度、开头多样性）与 `metrics`（`burstiness / lexicalDiversity / paragraphLengthCV / connectorDensityPer100 / citationMarkers` 等），仅作风格自检参考。

## 3. 辅助改写

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/rewrite` | JSON：`{text, mode?: light\|balanced\|deep, orderNo?}`。未携带有效已支付订单时返回 **402**：`{detail, code:"payment_required", orderNo?, quote?, ...}`；支付后携带 `orderNo` 再次提交即返回改写结果（`rewrittenText, engine, changes, stats, heuristics...`） |
| POST | `/api/rewrite/docx` | multipart：`file`（.docx）、`mode`、`orderNo?`。成功返回 `.docx` 附件，响应头 `X-PaperForge-Rewrite-Report` 为 URL 编码 JSON 统计；402/400 `rewrite_mismatch`/409 `order_consumed` 语义同文本 |

改写订单 `purpose=rewrite`，按原文与模式绑定；失败不消费，成功消费并记录 `consumedAt`。

## 4. 学校规则排版

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/format/profiles` | 可用规则列表：`items[]`（含内置 `dxat`/`generic` 与公开自定义规则）、`defaultProfileKey` |
| POST | `/api/format/profile/parse` | multipart：`requirementFile`（.docx）→ `{profile, evidence, warnings}`（仅解析不落库） |
| POST | `/api/format` | multipart：`file`、`profileId` 或 `profileJson`、`metadata?`（JSON 字符串）、`options?`（JSON 字符串）、`dryRun?`；`dryRun=true` 返回预检报告 JSON，否则返回 `.docx` 附件 |

排版报告字段：`success, profile, checks[{id,label,passed,detail}], allPassed, integrity{preserved,...}, sections, counts, tocInserted, tocEntries, metadata, missingSections, warnings, note`。

## 5. 自建库与批量互查

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/libraries` | 我加入的自建库列表：`{items:[{library, role, documentCount, memberCount}]}` |
| POST | `/api/libraries` | 创建：`{name, description?, scope?: class\|department\|group\|other}` |
| GET | `/api/libraries/{id}` | 详情（`library, role, documents[], membersCount` 等；文档列表不含全文） |
| PATCH | `/api/libraries/{id}` | 修改名称/说明/范围（owner/manager） |
| DELETE | `/api/libraries/{id}` | 删除库（仅 owner；级联文档、成员、剩余次数） |
| POST | `/api/library/{id}/import` | multipart：`file`（.docx/.pdf/.txt/.md）→ `{document, created}`；按内容哈希去重，重复时 `created=false` |
| DELETE | `/api/library/{id}/documents/{docId}` | 移除库内文档（owner/manager 或上传者本人） |
| GET | `/api/library/{id}/members` | 成员列表：`{items:[{userId,email,name,role,createdAt}]}` |
| POST | `/api/library/{id}/members` | 添加已有注册用户：`{email, role?: member\|manager}`（owner/manager） |
| DELETE | `/api/library/{id}/members/{userId}` | 移除成员/转让相关（owner） |
| POST | `/api/library/check` | multipart：`files`（可多个，1–50 篇）、`mode`（`vertical` 纵向/`horizontal` 横向，横向 ≥2 篇）、`libraryId`、`addToLibrary?`。返回 `taskId, orderNo, quote, wordCount, documentCount, mode, creditsUsed, requiresPayment` |
| POST | `/api/library/{id}/package` | 购买班级套餐：`{orderNo, amountCents, requiresPayment, ...}`；按当前网关支付，成功后库 `checkCredits += 50` |

说明：`POST /api/library/check` 生成的任务 `kind=library_batch`，报告仍通过 `/api/check/{taskId}/report` 与 `/report/download` 获取；`creditsUsed=true` 时不产生待支付订单并立即调度。

## 6. 投诉与反馈

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/complaints` | `{content(5–2000 字), orderNo?, contact?}`；登录用户 |

## 7. 管理后台（role=admin）

| 分组 | 方法与路径 | 说明 |
| --- | --- | --- |
| 总览 | GET `/api/admin/stats` | 用户/任务/订单/收入/退款/库/投诉等聚合 |
| 价格 | GET/PUT `/api/admin/pricing` | 字段 `*_cents`：paperpassPer1000Cents、paperpassFloorCents、academicPer1000Cents、privatePerItemCents、aigcPer1000Cents、rewritePer1000Cents、comboDiscountPercent、classPackagePriceCents；低于限价返回 422 `below_price_floor`，非法值 400 |
| 订单 | GET `/api/admin/orders?status=&purpose=&limit=` | 订单列表（含用户邮箱、任务状态） |
| 退款 | POST `/api/admin/orders/{orderNo}/refund` | `{amountCents?, reason?}`；省略 amountCents 为剩余全额；部分退款后订单为 `partially_refunded`；写审计 |
| 任务 | GET `/api/admin/tasks?status=&limit=` / POST `/api/admin/tasks/{taskId}/retry` | 列表与重试（仅 failed/expired 且缓存原文未过期） |
| 规则 | GET/POST `/api/admin/profiles`，PUT/DELETE `/api/admin/profiles/{id}` | POST 为 multipart：`name, school, description, isPublic, profileJson` 或 `requirementFile`；PUT 为 JSON：`name, school, description, isPublic, profile`；内置规则可改参数不可删 |
| 上游 | GET/PUT `/api/admin/upstream`，POST `/api/admin/upstream/test` | 字段：`paperpassMode(mock/http), paperpassApiUrl, paperpassApiToken, clearPaperpassToken, paperpassCallbackSecret, clearPaperpassSecret, zhuqueEnabled, zhuqueApiUrl, zhuqueApiKey, clearZhuqueKey`；令牌仅返回掩码；保存时拒绝含“知网/cnki”的配置 |
| 隐私 | GET/PUT `/api/admin/privacy`，POST `/api/admin/privacy/purge` | `textTtlSeconds(30–3600), reportRetentionDays(1–3650), allowUserAddToLibrary`；purge 清理过期缓存并返回 `purgedCacheEntries, expiredPendingTasks, recoveredQueuedTasks` |
| 其它 | GET `/api/admin/libraries`、`/api/admin/users?limit=200`、`/api/admin/complaints?status=`、PATCH `/api/admin/complaints/{id}`（`{status:"resolved"\|"open"}`）、GET `/api/admin/audit?limit=150` | 自建库、用户、投诉处理、审计日志 |

## 8. 支付回调与支付页

- `GET/POST /api/payments/{provider}/notify`：`provider` 为 `mock` / `epay` / `wechat` / `alipay`。各网关按自身协议验签并归一化事件；同一 `event_id` 只处理一次；金额与订单核对后置为 `paid` 并触发后续动作（检测排队/套餐到账/改写订单可消费）。
- `GET /pay/mock/{orderNo}`：Mock 网关的模拟收银台 HTML 页（点击确认调用 `/api/payments/mock/page-confirm` `{orderNo}`）。
- `GET /pay/wechat/{orderNo}` 与 `/pay/alipay/{orderNo}`：302 跳转到工作台订单页 `/#/pay/{orderNo}`（展示二维码/跳转支付与状态轮询）。
- 真实微信/支付宝/易支付的商户参数与环境变量见 [DEPLOYMENT.md](DEPLOYMENT.md)；未配置真实参数时保持 `mock` 即可完整验收业务流程。

## 9. 常用错误码

| HTTP | code 示例 | 含义 |
| --- | --- | --- |
| 400 | `invalid_check_types` / `invalid_library` / `rewrite_mismatch` / `empty_document` / `document_parse_error` | 参数或文档问题 |
| 401 | `unauthorized` / `invalid_token` | 未登录/令牌失效 |
| 402 | `payment_required` | 需要先完成支付（报告下载/改写） |
| 403 | `forbidden` / `admin_required` | 无权限（非库成员、非管理员） |
| 404 | `task_not_found` / `order_not_found` / `library_not_found` | 资源不存在或不属于当前用户 |
| 409 | `task_not_pending_payment` / `order_consumed` / `report_not_ready` / `task_not_retryable` / `temp_text_expired` | 状态冲突 |
| 413 | `file_too_large` | 超过上传上限 |
| 422 | `below_price_floor` | 售价低于 PaperPass 上游限价（1.4 元/千字） |
| 429 | `rate_limited` | 登录/注册频率受限 |