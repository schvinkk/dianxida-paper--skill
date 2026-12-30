# 免费论文体检（Preflight）

> 版本：v1.3.0 · 引擎 `preflight-1.0` · 对应接口 `POST /api/preflight/upload`、CLI `paperforge preflight`

「论文体检」是 PaperForge 面向**第一次写论文、不知道从哪检查起**的普通学生与导师的免费入口：不用注册、不用付费、原文不落盘，上传 `.docx / .pdf / .txt / .md` 后，在内存中完成结构、引用、行文与学术规范四项自检，输出一张百分制体检单和按优先级排序的修改清单。

它不是查重，也不是 AIGC 检测，更不是学校官方审查结论；它的作用是把「论文还缺什么、先改哪几处、下一步去哪」讲清楚，让用户自然走到四维检测、学校规则排版与辅助改写。

## 1. 四维检查与评分

总分 100 分，按论文提交前的风险权重分配：

| 维度 | 满分 | 检查内容 | 常见可执行建议 |
| --- | --- | --- | --- |
| 论文结构 | 40 | 摘要、关键词、绪论/引言、文献综述、研究方法、结果与分析、讨论、结论、参考文献、致谢 10 类常见章节；支持 Word 标题样式、Markdown 标题与无样式启发式大纲 | 补充缺失章节；统一标题层级；为缺失章节套用学校规则排版 |
| 引用规范 | 25 | 正文 `[n]` 编号（含区间展开）与作者-年份引用；正文引用 ↔ 参考文献双向核对；GB/T 7714 类型标识（`[J]`/`[M]`/`[D]` 等）与出版年份 | 补齐正文引用、删除未引用文献、补全文献类型/年份、统一编号顺序 |
| 行文规范 | 20 | 正文字数、段落数、平均段长、平均句长、超长句占比、章节标题数量、标题重复/模板化线索 | 拆分超长段落与长句、补全章节小标题、降低模板化表达 |
| 学术规范 | 15 | 待填写占位符（如 `此处填写`、`待补充`、`TODO`、`XXX`）、空括号/空引用位、完全重复段落、标题线索 | 清理占位符与空括号、排查误粘贴重复段落 |

分级：`规范良好`（≥85）、`基本规范`（≥70）、`需要完善`（≥55）、`重点修改`（<55）。具体反馈以报告中的 `grade` 与 `summary` 为准。

## 2. 怎么用

### Web 工作台（推荐）

1. 打开 `/#/preflight`，或从首页点击「先做免费论文体检」。
2. 拖入论文文件；上传即解析，**无需登录**，不写入任务、订单或数据库。
3. 查看综合得分、四维分数条、优先修改清单、章节结构与大纲、引用核对明细、行文指标与学术规范清单。
4. 点击「复制报告」或「下载 Markdown 报告」保存；也可以点建议里的按钮继续进入学校规则排版、辅助改写或四维检测。

### CLI（本地离线）

```bash
# 终端摘要
paperforge preflight 我的论文.docx

# 导出完整 JSON 与 Markdown 报告
paperforge preflight 我的论文.docx --json preflight.json --md preflight.md

# 将完整 JSON 打印到标准输出（便于管道处理）
paperforge preflight 我的论文.pdf --json-stdout
```

### HTTP API（公开，无需令牌）

```bash
curl -s -X POST http://127.0.0.1:8000/api/preflight/upload \
  -F "file=@我的论文.docx"
```

- `POST /api/preflight/upload`：`multipart/form-data`，字段 `file`（必填）；返回体检 JSON 报告。
- 加上 `format=md` 时返回 `text/markdown` 附件，下载文件名 `paperforge-preflight.md`。
- 错误码：`file_required`（缺少文件，400）、`document_parse_error`（解析失败，422）、`file_too_large`（超出大小限制，413）。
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
```

类型声明见 [`sdk/paperforge-api.d.ts`](../sdk/paperforge-api.d.ts)（`PreflightReport`、`PreflightAction` 等）。

## 3. 报告结构（JSON 主要字段）

| 字段 | 说明 |
| --- | --- |
| `engineVersion` | 引擎版本，当前 `preflight-1.0` |
| `file` | 脱敏文件名 `name`、格式 `format`、字数 `wordCount`、字符数 `charCount`、段落数 `paragraphCount`、页数 `pageCount`（PDF 可得时）、标题线索 `titleHint` |
| `score` / `grade` / `summary` | 综合得分、等级与一句话总结 |
| `dimensions[]` | 四维分数条数据（`key / label / score / max / summary`） |
| `structure` | 章节识别结果 `sections[]`（`key / label / required / found / heading / chars`）、缺失章节 `missing[]`、识别大纲 `outline[]`、标题数量 `headingCount` 与编号标题数 `numberedHeadingCount` |
| `citations` | 文献条目预览 `entriesPreview[]`、正文编号 `citedNumbers[]`、`numberedCitationCount`、`numberedReferenceCount`、`inTextCitationCount`、`authorYearCitationCount`、缺失文献 `missingReferences[]`、未引用文献 `unusedReferences[]`、`withTypeMarker`、`withYear`、`issues[]` 与分数 |
| `writing` | 正文段落数 `paragraphCount`、平均段长 `averageParagraphChars`、平均句长 `averageSentenceChars`、长句比例 `longSentenceRatio`、超长段落数 `longParagraphCount`、重复段落数 `duplicateParagraphCount`、句长变化 `sentenceLengthVariation`、`highlights[]` 与 `issues[]` |
| `compliance` | 占位符命中 `placeholderHits[]`、空括号数量 `emptyBracketCount`、重复段落数量 `duplicateParagraphCount`、检查项 `checks[]`、分数 |
| `actions[]` | 按严重级别排序的优先修改清单（`priority / severity / title / detail / ctaLabel / ctaHref`） |
| `disclaimer` | 合规边界声明 |
| `markdown` | 与页面一致的完整 Markdown 报告 |

## 4. 隐私与合规

- **不落盘**：文件字节只在请求内存中解析，不上传第三方、不写临时文件、不建检测任务、不建订单。
- **不登录也能用**：`/#/preflight` 与 `POST /api/preflight/upload` 均为公开入口。
- **文件名脱敏**：返回和展示的 `file.name` 按 PaperForge 统一规则脱敏（如 `pf***.docx`）。
- **边界透明**：报告末尾固定附免责声明；页面同时提示「体检之后怎么做」，不承诺降重、降 AIGC 率或通过任何官方审核。
- **扫描件说明**：扫描版 PDF 无可提取文字时会明确提示，不强行给分。

## 5. 边界与后续路线

- 当前为**规则 + 启发式**本地分析：不做语义级学术评价，不判断内容创新性。
- 参考文献核对面向常见中文 `[n]` 顺序编码制与作者-年份制；特殊体例（如脚注制、EndNote 域）可能识别不全，以人工复核为准。
- 后续可将「体检建议 → 学校规则排版 / 辅助改写 / 四维检测」做成跨页状态保留（把体检结果带进后续页面），以及基于可选大模型接口的表达层建议（保持默认可离线、可解释）。

## 6. 测试

- `tests/test_preflight.py`（6 项）：完整论文高分、缺章节/引用/占位符/重复段、英文与作者-年份引用、Word 样式大纲与 Markdown 报告、公开 API 与下载/错误分支、CLI 输出。
- SDK：`node --test sdk/paperforge-api.test.mjs` 覆盖 `preflight()`（5 项中 1 项）。
- 全量：`python -m pytest tests -q`（78 项）。
