# 免费论文体检 2.0（Preflight 2.0）

> 版本：v2.0.0 · 引擎 `preflight-2.0` · 对应接口 `POST /api/preflight/upload`、CLI `paperforge preflight`、Web `/#/preflight`

「论文体检」是 PaperForge 面向**第一次写论文、不知道从哪检查起**的普通学生与导师的免费入口：不用注册、不用付费、原文不落盘，上传 `.docx / .pdf / .txt / .md` 后，在内存中完成结构、引用、行文与学术规范四项自检，输出一张百分制体检单、按优先级排序的修改清单，以及一份可编辑的 Word 报告。

它不是查重，也不是 AIGC 检测，更不是学校官方审查结论；它的作用是把「论文还缺什么、先改哪几处、下一步去哪」讲清楚，让用户自然走到参考文献工坊、四维检测、学校规则排版与辅助改写。

## 1. v2.0 升级要点

| 能力 | v1.3 | v2.0 |
| --- | --- | --- |
| 章节识别 | 只按别名精确匹配标题 | `_match_section_specs` 模糊匹配：「第三章 实证结果与分析」「结果与讨论」「结论与政策建议」「结论与启示」等均能识别；支持「摘要：/关键词：」行内写法 |
| 结构检查 | 只看是否缺章节 | 新增摘要字数（中文约 150–400 字、英文约 120–300 词）、关键词数量（3–6 个）、英文摘要配套、章节顺序（参考文献早于正文/结论）检查 |
| 引用分析 | `[n]` + 作者-年份双向核对 | 新增首次引用顺序、重复文献（标准化签名 + DOI）、编号跳号检测；存在编号引用时始终检查未引用文献，不再因混用作者-年份而跳过；新增 `mixed_citation_style / duplicate_references / reference_number_gap / citation_order` 问题 |
| 行文分析 | 段长、句长、重复段 | 新增口语化、空泛套话、绝对化表述检测（`writing.styleHits`）与对应问题提示 |
| 学术规范 | 占位符、空括号、重复粘贴 | 新增图表标题识别（「表 1 名称 / 图 1 名称」）、正文提及核对、重复标题、未引用图表与编号跳号检查（`compliance.figuresTables`） |
| 导出 | Markdown / 复制 | 新增**可编辑 Word 报告**（`.docx`，纸上书房样式，含封面、得分盒、四维表、优先修改清单、结构/引用/行文/规范明细与下一步路线） |
| 结果页 | 静态展示 | 新增 Word 报告主按钮、摘要/关键词信息条、图表标题清单、未引用文献预览、参考文献工坊直达入口 |
| 连续使用 | 无 | 每次体检在本机浏览器保存分数与问题快照；修改后再次上传自动展示「与上次体检对比」（分数变化、四维增减、已解决/新增问题） |

## 2. 四维检查与评分

总分 100 分，按论文提交前的风险权重分配：

| 维度 | 满分 | 检查内容 | 常见可执行建议 |
| --- | --- | --- | --- |
| 论文结构 | 40 | 摘要、关键词、绪论/引言、文献综述、研究方法、结果与分析、讨论、结论、参考文献、致谢 10 类常见章节（模糊匹配标题）；摘要字数、英文摘要配套、关键词数量、章节顺序；Word 标题样式 / Markdown 标题 / 无样式启发式大纲 | 补充缺失章节；补全摘要与关键词；调整章节顺序；统一标题层级 |
| 引用规范 | 25 | 正文 `[n]` 编号（含区间展开）与作者-年份引用；正文引用 ↔ 参考文献双向核对；GB/T 7714 类型标识与出版年份；首次引用顺序、重复文献、编号跳号、体例混用 | 补齐正文引用、核对未引用文献、合并重复文献、补全类型/年份、统一体例与编号顺序 |
| 行文规范 | 20 | 正文字数、段落数、平均段长、平均句长、超长句占比、章节标题数量、标题重复/模板化线索；口语化、空泛套话、绝对化表述提示 | 拆分超长段落与长句、补全小标题、替换口语化/套话表达 |
| 学术规范 | 15 | 待填写占位符（`此处填写`、`待补充`、`TODO`、`XXX` 等）、空括号/空引用位、完全重复段落；图表标题识别、正文提及、重复标题与编号跳号 | 清理占位符与空括号、排查误粘贴重复段落、为未在正文引用的图表补上「如表 1 所示」 |

分级：`规范良好`（≥85）、`基本规范`（≥70）、`需要完善`（≥55）、`重点修改`（<55）。具体反馈以报告中的 `grade` 与 `summary` 为准。

## 3. 怎么用

### Web 工作台（推荐）

1. 打开 `/#/preflight`，或从首页点击「先做一次免费论文体检」。
2. 拖入论文文件；上传即解析，**无需登录**，不写入任务、订单或数据库。
3. 查看综合得分、四维分数条、优先修改清单、章节结构与大纲、引用核对明细、行文指标、学术规范清单与图表标题表。
4. 点击「下载 Word 报告（可编辑）」得到 `.docx` 报告；也可下载 Markdown、复制报告。
5. 修改论文后再次上传，页面顶部会自动展示「与上次体检对比」；点击「参考文献工坊」可继续整理文末文献。

### CLI（本地离线）

```bash
# 终端摘要
paperforge preflight 我的论文.docx

# 导出完整 JSON、Markdown 与可编辑 Word 报告
paperforge preflight 我的论文.docx --json preflight.json --md preflight.md --docx preflight.docx

# 将完整 JSON 打印到标准输出（便于管道处理）
paperforge preflight 我的论文.pdf --json-stdout
```

### HTTP API（公开，无需令牌）

```bash
curl -s -X POST http://127.0.0.1:8000/api/preflight/upload \
  -F "file=@我的论文.docx"

# 下载可编辑 Word 体检报告（也支持 format=md / markdown）
curl -s -X POST http://127.0.0.1:8000/api/preflight/upload \
  -F "file=@我的论文.docx" -F "format=docx" -o paperforge-preflight-report.docx
```

- `POST /api/preflight/upload`：`multipart/form-data`，字段 `file`（必填）、`format`（可选：`json` 默认 / `md` / `markdown` / `docx`）。
- `format=md` 返回 `text/markdown` 附件 `paperforge-preflight.md`；`format=docx` 返回 Word 附件 `paperforge-preflight-report.docx`。
- 错误码：`file_required`（缺少文件，400）、`document_parse_error`（解析失败，422）、`file_too_large`（超出大小限制，413）、`invalid_format`（不支持的导出格式，400）。
- 仅内存解析，不创建检测任务、不创建订单、不写入数据库，也不进入访问日志正文。

### JavaScript SDK

```js
const pf = new PaperForge.PaperForgeClient({ baseUrl: location.origin });

// 返回完整 PreflightReport（无需登录）
const report = await pf.preflight(fileInput.files[0]);
console.log(report.score, report.grade, report.actions);

// 直接拿到 Markdown 报告 Blob
const md = await pf.preflightReportMarkdown(fileInput.files[0]);
PaperForge.saveBlob(md.blob, md.filename);

// 直接拿到可编辑 Word 体检报告 Blob
const word = await pf.preflightReportDocx(fileInput.files[0]);
PaperForge.saveBlob(word.blob, word.filename);
```

类型声明见 [`sdk/paperforge-api.d.ts`](../sdk/paperforge-api.d.ts)（`PreflightReport`、`PreflightAction`、`PreflightStructure` 等）。

## 4. 报告结构（JSON 主要字段）

| 字段 | 说明 |
| --- | --- |
| `engineVersion` | 引擎版本，当前 `preflight-2.0` |
| `file` | 脱敏文件名 `name`、格式 `format`、字数 `wordCount`、字符数 `charCount`、段落数 `paragraphCount`、页数 `pageCount`（PDF 可得时）、标题线索 `titleHint` |
| `score` / `grade` / `summary` | 综合得分、等级与一句话总结 |
| `dimensions[]` | 四维分数条数据（`key / label / score / max / summary`） |
| `structure` | 章节识别 `sections[]`、缺失章节 `missing[]`、识别大纲 `outline[]`、`headingCount`、`numberedHeadingCount`；**v2.0 新增** `abstract`（是否找到、中/英文字数或词数、英文摘要是否配套）、`keywords`（数量与关键词列表）、`issues[]`（结构问题，带 `code / severity / message`） |
| `citations` | 文献条目预览 `entriesPreview[]`、正文编号 `citedNumbers[]`、`numberedCitationCount`、`numberedReferenceCount`、`inTextCitationCount`、`authorYearCitationCount`、缺失文献 `missingReferences[]`、未引用文献 `unusedReferences[]`、`unusedPreviews[]`、`withTypeMarker`、`withYear`、`issues[]` 与分数；**v2.0 新增** `duplicateReferenceCount`、`duplicateReferences[]`、`referenceNumberGaps[]`、`firstAppearanceOrder` |
| `writing` | 正文段落数 `paragraphCount`、平均段长 `averageParagraphChars`、平均句长 `averageSentenceChars`、长句比例 `longSentenceRatio`、超长段落数 `longParagraphCount`、重复段落数 `duplicateParagraphCount`、句长变化 `sentenceLengthVariation`、`highlights[]`、`issues[]`；**v2.0 新增** `styleHits[]`（口语化/套话/绝对化类别、命中词与次数）、`styleHitCount` |
| `compliance` | 占位符命中 `placeholderHits[]`、空括号数量 `emptyBracketCount`、重复段落数量 `duplicateParagraphCount`、检查项 `checks[]`、分数；**v2.0 新增** `figuresTables`（`captions[]` 图表标题、`mentioned` 正文提及编号、`issues[]` 未引用/重复/跳号问题） |
| `actions[]` | 按严重级别排序的优先修改清单（`priority / severity / title / detail / ctaLabel / ctaHref`） |
| `disclaimer` | 合规边界声明 |
| `markdown` | 与页面一致的完整 Markdown 报告（含 v2.0 新增的摘要/关键词、结构问题、表达提示与图表标题说明） |

## 5. 隐私与合规

- **不落盘**：文件字节只在请求内存中解析，不上传第三方、不写临时文件、不建检测任务、不建订单；下载 Word 报告时也不会将原文或报告写入服务器数据库。
- **不登录也能用**：`/#/preflight` 与 `POST /api/preflight/upload` 均为公开入口。
- **文件名脱敏**：返回、展示与 Word 报告中的 `file.name` 按 PaperForge 统一规则脱敏（如 `pf***.docx`）；原始文件名仅用于服务端解析完成后即刻丢弃。
- **本机对比快照**：Web 页面将最近一次的分数、四维分和问题标题保存在浏览器 `localStorage`（键 `pf_preflight_last_v2`），仅用于下一次同浏览器体检对比，不包含论文原文、文件名或命中文本，也不会上传服务器；清除浏览器站点数据即可删除。
- **边界透明**：报告末尾固定附免责声明；页面同时提示「体检之后怎么做」，不承诺降重、降 AIGC 率或通过任何官方审核。
- **扫描件说明**：扫描版 PDF 无可提取文字时会明确提示，不强行给分。

## 6. 边界与后续路线

- 当前为**规则 + 启发式**本地分析：不做语义级学术评价，不判断内容创新性。
- 参考文献核对面向常见中文 `[n]` 顺序编码制与作者-年份制；特殊体例（如脚注制、EndNote 域）可能识别不全，以人工复核为准；需要逐条整理与导出时使用「参考文献工坊」。
- 图表标题识别面向「表 1 名称 / 图 1 名称」等常见题注写法，复杂编号（如「表 1-1」「图 2(a)」）可能提取不全，以人工复核为准。
- 后续可将「体检建议 → 学校规则排版 / 辅助改写 / 四维检测」做成跨页状态保留（把体检结果带进后续页面），以及基于可选大模型接口的表达层建议（保持默认可离线、可解释）。

## 7. 测试

- `tests/test_preflight.py`（6 项）：完整论文高分、缺章节/引用/占位符/重复段、英文与作者-年份引用、Word 样式大纲与 Markdown 报告、公开 API 与下载/错误分支、CLI 输出。
- `tests/test_preflight_v2.py`（5 项）：带前缀章节标题模糊匹配、摘要/关键词/英文摘要与章节顺序问题、重复文献/编号跳号/体例混用与首次引用顺序、口语化/套话/绝对化提示、图表标题与正文引用核对、Word 报告导出与错误分支。
- SDK：`node --test sdk/paperforge-api.test.mjs` 覆盖 `preflight()`、`preflightReportMarkdown()` 与 `preflightReportDocx()`（共 6 项中 3 项）。
- 全量：`python -m pytest tests -q`（88 项）。
