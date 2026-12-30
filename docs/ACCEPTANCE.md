# 需求验收矩阵

对照需求文档《论文查重板块设计》（含基础双链路 + 升级四线与 10 条验收标准），逐条给出实现位置与验证方式。

> 说明：对于需要真实商户/上游资质的环节（真实 PaperPass、微信支付、支付宝、易支付、外部 AIGC/LLM），仓库内提供完整适配与配置入口，并已用 Mock/离线协议级测试走通闭环；**未使用任何真实凭据做线上扣款或真实 PaperPass 查询**。切换真实凭据前请按 [DEPLOYMENT.md](DEPLOYMENT.md) 完成小额联调。

## 一、10 条验收标准

| # | 验收标准 | 实现与位置 | 验证证据 |
| --- | --- | --- | --- |
| 1 | 上传一篇 Word/PDF，能正确解析字数并预估价格 | `text.parse_document` 内存解析 .docx/.pdf/.txt/.md；`services.quote_check` 按千字向上取整、按篇计费、3 项及以上组合折扣；`POST /api/check/upload` 返回 `wordCount/quote/estimatedPriceCents` | `tests/test_core.py`（解析/规范化）、`tests/test_platform_flow.py`（上传→报价）、CLI `test_cli_check_multi_engine_reports`；Web e2e 上传后显示字数与预估 |
| 2 | 支付后 PaperPass 返回报告，相似度、片段高亮正常 | `providers/paperpass.py`（Mock 演示 + 真实 HTTP 客户端 submit/query/report/balance、结果归一化）；`services._run_check_pipeline`；`report.py` 分数卡片/高亮片段/来源渲染；报告 HTML/MD/PDF/**Word(docx)**/JSON 下载 | `tests/test_providers.py`（协议/归一化/限价/拒绝知网）、`tests/test_platform_flow.py`（上传→Mock 支付→报告→下载 5 种格式）、`tests/test_report_docx_and_security.py`（docx 结构/高亮/AIGC 表）、Web e2e（5 种格式下载含 Word） |
| 3 | 自建库导入 10–20 篇测试论文后，能查出库内相似片段 | `library_documents` 内容哈希去重；`POST /api/library/{id}/import`；`SimilarityEngine.against_library` 输出高亮片段与来源；批量纵向查重 | `tests/test_platform_library_admin.py`（导入/去重/纵向互查/权限）、Web e2e（导入 2 篇→纵向查重报告）、CLI `test_cli_library_vertical_and_horizontal` |
| 4 | 同一批次文件横向互查能返回互相命中的结果 | `SimilarityEngine.horizontal_check` 两两比对、相似文档对、每篇最高/平均相似度；`POST /api/library/check`（mode=horizontal） | `tests/test_core.py`（横向互查）、Web e2e（同批文件横向结果）、CLI 横向测试（3 篇→pair 相似度>50%） |
| 5 | 普通用户检测后，论文没有自动进入自建库 | 默认 `addToLibrary=false`；仅请求显式勾选且管理员开关允许时才入用户有权限的库；入库按 SHA-256 去重 | `tests/test_platform_library_admin.py`（默认不入库/显式勾选入库/开关关闭拒绝）、`tests/test_admin_import_and_defaults.py`（检测完成并支付后库文档数仍为 0）、Web e2e 首页默认不勾选 |
| 6 | 管理员主动入库后才参与后续比对 | 管理员可访问所有自建库（`library_role` 返回 admin）；`POST /api/library/{id}/import` 管理员可导入；后台“投诉与支持 → 自建库”新增“管理文档”跳转 `/#/library/{id}` 主动导入/移除；导入后即参与纵向比对 | `tests/test_admin_import_and_defaults.py`（管理员对用户库导入→用户纵向互查命中库内片段且报告可下载，列表不泄露全文）、`tests/test_platform_library_admin.py`、`admin.js` 自建库管理入口 |
| 7 | 数据库和磁盘查不到用户原始文件 | 上传文件只在内存解析，不写临时文件；`tasks` 无原文字段，仅存指标摘要与命中片段；原文仅存进程内 TTL 缓存；完成后删除；报告片段为摘录而非全文；自建库仅在主动导入/勾选时保存全文 | 架构与代码审计（`text.py`/`cache.py`/`database.py`/`services.py`）；`tests/test_platform_flow.py`（缓存清理/过期退款）、`tests/test_platform_extended.py`（清理接口）；`docs/PRIVACY_AND_COMPLIANCE.md` |
| 8 | 售价配置不低于 PaperPass 限价 | 默认 `paperpass_per_1000_cents=200`，限价 `paperpass_floor_cents=140`（¥1.40/千字）；保存低于限价返回 422 `below_price_floor`，下单时再次校验阻止 | `tests/test_platform_extended.py`（限价守卫/公开价目）、`tests/test_platform_library_admin.py`（后台改价） |
| 9 | 订单支付回调幂等，失败可退款 | `payment_events (provider,event_id)` 唯一键去重；回调验签+金额/订单状态核对；检测项失败按项净额自动退款、全失败/过期全额退款、后台全额/部分退款、套餐次数退回；所有退款写审计与订单状态 | `tests/test_platform_flow.py`（回调幂等/失败退款/后台退款）、`tests/test_platform_extended.py`（部分退款/改写失败不消费/订单 meta）、Web e2e（后台退款+投诉） |
| 10 | 隐私政策页面可访问，内容与实现一致 | Web `/#/privacy`（兼容 `/privacy`）；`GET /api/privacy` 返回 TTL、保留天数、承诺、上游处理者、用户权利；后台隐私开关可调 TTL/保留天数/入库开关并清理过期 | `tests/test_platform_flow.py`（隐私接口/页面托管/设置）、Web e2e 冒烟（未登录可访问隐私页）、`docs/PRIVACY_AND_COMPLIANCE.md` 与实际代码逐项对照 |

## 二、基础双链路与升级四线

| 能力 | 状态 | 位置 |
| --- | --- | --- |
| PaperPass 公共库代理（submit/query/report/balance 封装、凭证加密存库/环境变量、限价 1.4 元/千字、不接知网） | 已完成（Mock 演示 + HTTP 适配） | `providers/paperpass.py`、后台“上游配置/价格与限价” |
| 自建库互检（班级/院系/小组库、成员角色、管理员导入、纵向/横向、高亮、权限隔离、套餐次数） | 已完成 | `platform/services.py`、`paper/web/js/pages/library*.js`、`library*.py` 测试 |
| 公开学术源预检（OpenAlex/Crossref/Semantic Scholar，仅题录摘要，逐源状态） | 已完成（离线可降级） | `academic.py`、`tests/test_providers.py` |
| AIGC 疑似度预检 + 辅助改写（可解释、保护数字引用、Word 改写、订单闭环） | 已完成（AIGC 启发式 2.0：9 类信号 + 扩展 metrics；上传魔数/结构/压缩炸弹/XXE 加固） | `aigc.py`、`rewrite.py`、`text.py`、`/api/rewrite*`、`tests/test_platform_extended.py`、`tests/test_report_docx_and_security.py` |
| 学校规则排版（dxat/generic、学校要求 Word 解析、自定义规则、三线表/目录/分节、原文完整性校验） | 已完成（由原 Skill 升级） | `formatting/formatter.py`、`profile.py`、`data/profiles/*.json`、`tests/test_core.py`、CLI 测试 |
| 免费论文体检（v1.3.0：结构/引用/行文/学术规范四维、优先修改清单、Markdown 报告、免登录不落盘，CLI/API/SDK/Web 全形态） | 已完成 | `paperforge/preflight.py`、`POST /api/preflight/upload`、`paperforge preflight`、`/#/preflight`、`tests/test_preflight.py`、`docs/PREFLIGHT.md` |
| 免费论文体检 2.0（v2.0.0：模糊章节/摘要关键词/顺序、引用顺序/重复/跳号/体例、口语化/套话/绝对化、图表标题引用、可编辑 Word 报告、本机修改前后对比；CLI `--docx`、API `format=docx`、SDK `preflightReportDocx`） | 已完成 | `paperforge/preflight.py`（`preflight-2.0`）、`preflight_docx.py`、`docx_style.py`、`tests/test_preflight_v2.py`、`docs/PREFLIGHT.md` |
| 参考文献工坊（v2.0.0：粘贴/上传整篇论文、GB/T 7714 常见格式、类型推断、缺项/重复/编号检查、`[1]` 重编号、规范化列表与可编辑 Word 清单；公开页 `/#/refs`、公开 API/CLI/SDK 全形态） | 已完成 | `paperforge/references.py`、`references_docx.py`、`POST /api/tools/references[/upload]`、`paperforge refs`、`/#/refs`、`tests/test_references.py`、`docs/REFERENCES.md` |
| 纸上书房视觉主题（v1.2.0 起：暖纸 + 松墨绿 + 赭石，全站组件与响应式） | 已完成 | `paperforge/web/styles.css`、`docs/assets/*.png`、`docs/BENCHMARK-UI.md` |
| 订单支付闭环（微信/支付宝/易支付/Mock、幂等回调、失败/部分失败退款、班级套餐、后台退款） | 已完成（真实商户待配置联调） | `providers/payments.py`、`platform/services.py`、`tests/test_providers.py`、`tests/test_platform_flow.py` |
| 前端页面（上传首页、检测类型与预估、支付页、四维报告、我的记录、自建库入口/详情、辅助改写、规则排版、隐私说明） | 已完成 | `paperforge/web/`，Web e2e 覆盖主要路径 |
| 后台管理（运营总览、上游配置、价格与限价提醒、订单/退款、自建库、任务重试、规则管理、隐私开关、投诉/用户/审计） | 已完成 | `admin.js`、`/api/admin/*`，后端与 Web 冒烟/完整 e2e 覆盖 |
| 规定接口契约 `/api/check/upload`、`/api/check/{taskId}/pay`、`/api/check/{taskId}/report`、`/api/library/{id}/import`、`/api/library/check` | 已完成（全部鉴权，另有 `/api/libraries/*` 别名） | `docs/API.md`、`platform/app.py`、`tests/test_platform_flow.py` |
| 多形态（AI Skill / CLI / Web / API / JS+TS SDK / Docker / CI） | 已完成（含 `docs/openapi.json`、`sdk/paperforge-api.d.ts`、`docs/INTEGRATION.md`） | `SKILL.md`、`paperforge-skill.zip`、`paperforge/cli.py`、`sdk/paperforge-api.js`、`Dockerfile`、`.github/workflows/ci.yml` |

## 三、自动化测试清单

| 测试集 | 覆盖 | 结果 |
| --- | --- | --- |
| `tests/test_core.py`（18） | 文本解析/规范化/字数、相似度纵向+横向、学术源、AIGC、改写、排版规则与完整性、报告渲染 | 18 passed |
| `tests/test_providers.py`（8） | PaperPass 协议/归一化/限价/拒绝知网、支付网关签名/回调/退款 | 8 passed |
| `tests/test_platform_flow.py`（8） | 注册登录、上传报价、Mock 支付回调幂等、报告与下载、过期/失败退款、隐私、权限 | 8 passed |
| `tests/test_platform_library_admin.py`（6） | 自建库 CRUD/导入去重/纵向/横向/成员/套餐、后台定价/退款/重试/规则/上游/隐私/投诉/审计 | 6 passed |
| `tests/test_platform_extended.py`（4） | 公开价目、支付跳转、限价守卫、订单 meta、Word 改写支付闭环/不匹配不消费/失败不消费、CORS expose headers、SPA 资源 | 4 passed |
| `tests/test_cli.py`（8） | CLI doctor/profile/check 四格式报告/自建库纵横/文本与 Word 改写/排版预检与生成/规则解析/报告重渲染/错误处理 | 8 passed |
| `tests/test_admin_import_and_defaults.py`（1） | 验收 5/6 专项：默认检测不入库、管理员向用户自建库导入、导入后纵向互查命中并可下载报告 | 1 passed |
| `tests/test_report_docx_and_security.py`（4） | Word 报告（check/batch 结构、高亮、AIGC 表、页脚域）、UTF-16 文本、二进制伪装/伪 docx/损坏 PDF 拒绝、zip 条目/压缩炸弹/XXE 防护 | 4 passed |
| `tests/test_docs_contract.py`（2） | OpenAPI 静态快照与运行时一致、operationId 唯一、版本与 SDK 资产/类型声明同步 | 2 passed |
| `node --test sdk/paperforge-api.test.mjs`（4） | SDK 认证/错误映射/上传/轮询/下载（含 docx）/Word 改写响应头/后台 multipart | 4 passed |
| 本地 Web 集成 harness（jsdom + 真实 FastAPI ASGI worker，9 场景） | 注册/隐私投诉、上传三检测项→支付→报告→5 种格式下载（含 docx）、我的记录、自建库创建→导入去重→成员/设置→套餐抵扣→支付互查、文本改写 402→支付→恢复、Word 改写、排版预检/生成、后台 8 标签页全操作、未授权跳转 | 9/9 passed（临时测试设施，不随仓库提交） |
| 打包验证 | `pip install --no-deps --target ... .` 构建 wheel，确认 `paperforge/web/**`（22 个文件）与 `data/profiles/*.json` 已打入（v2.0.0 复验） | 通过 |

共计 **59 个 pytest + 4 个 Node SDK 测试**全部通过，另完成 9 个 Web 端到端场景验证。

## 四、已知边界与上线前待办

1. **真实凭据联调**：PaperPass 真实上游、微信支付 v3、支付宝当面付、易支付需要自备签约资质与证书；建议按 [DEPLOYMENT.md](DEPLOYMENT.md) 完成真实小额联调后再开站收费。
2. **微信 Native 二维码渲染**：未引入二维码图片库，工作台订单页展示支付链接/代码文本并支持复制，可跳转微信完成支付；如需内嵌二维码可后续接入前端二维码库或由后端出图。
3. **单进程部署**：任务线程与 TTL 缓存为进程内资源，默认单 worker；多实例扩展需接入共享缓存/队列（架构文档已给出路线）。
4. **数据库迁移**：当前首次启动自动建表，未内置 Alembic；跨版本升级前备份或按维护窗口处理。
5. **旧版排版脚本**：`scripts/merge_thesis.py` 保留作为兼容参考，新流程统一使用 `paperforge format` / 工作台“学校规则排版”。
6. **报告口径**：所有报告均含免责声明；公开学术源仅比对题录与摘要，AIGC 为疑似度估算，均不等同于学校/官方结论；平台不承诺降重或降低 AIGC 率结果。