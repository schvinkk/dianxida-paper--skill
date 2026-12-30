# 参考文献工坊（References Workshop）

> 版本：v2.0.0 · 引擎 `references-1.0` · 对应接口 `POST /api/tools/references`、`POST /api/tools/references/upload`、CLI `paperforge refs`、Web `/#/refs`

「参考文献工坊」是 PaperForge v2.0 新增的免费公开工具，用来解决论文文末「文献格式不统一、缺年份/缺类型标识、重复粘贴、编号错乱」这些高频又琐碎的问题。它把零散的中文参考文献整理成统一的 GB/T 7714 常见格式，逐条标出可疑之处，并输出一份可以继续编辑的 Word 文献清单。

与「论文体检」的分工：体检负责回答「正文引用和文献表有没有对上、哪些文献疑似未引用」，参考文献工坊负责「把文献表本身逐条整理规范、补全与查错」。两者都免登录、不落盘、不保存原文。

## 1. 它能做什么

| 能力 | 说明 |
| --- | --- |
| 多格式输入 | 直接粘贴大段文献列表（每行一条，或整段连续编号）；也可上传整篇论文 `.docx / .pdf / .txt / .md`，自动定位「参考文献」章节；文献文件同样可直接上传 |
| 编号识别与拆分 | 支持 `[1]`、`［1］`、`[1][2]` 连续编号、`1.` / `1、` 编号；同一行多个 `[n]` 时自动拆成独立条目；保留原始编号 `originalNumber` |
| 统一 GB/T 7714 常见格式 | 规范为「作者. 题名[类型]. 出处, 年份, 卷(期): 页码.」/ 学位论文「作者. 题名[D]. 城市: 学校, 年份.」/ 电子资源「作者. 题名[EB/OL]. (日期). URL.」等常见写法 |
| 文献类型标识推断 | 原文缺少 `[J]` 等标识时，按题名/出处/机构/关键词与 URL 推断 `[J] 期刊`、`[M] 图书/专著`、`[D] 学位论文`、`[C] 会议论文`、`[N] 报纸文章`、`[R] 报告`、`[S] 标准/专利`、`[P] 专利`、`[EB/OL] 电子资源`，并明确标记「已补全 · 请核对」 |
| 字段完整度检查 | 逐条检查作者、题名、类型标识、出版年份、出处（刊名/出版社/学校/URL/DOI），提示「缺作者 / 缺题名 / 缺出版年份 / 缺出处」 |
| 重复文献检测 | 用标准化签名（作者+题名+年份+出处，忽略标点/编号/类型）与 DOI 双重判重，重复条目给出 `duplicateOf` 并建议合并 |
| 编号体检 | 检测编号重复、编号跳号（如缺 `[5][6]`）与编号体例混用（如 `[1]` 与 `1.` 混用），并在整理结果中按出现顺序从 `[1]` 重新编号 |
| 导出与复制 | 逐条复制规范结果、复制全部结果、下载 **可编辑 Word 清单**（`.docx`，含逐条提示与使用建议）或 Markdown / JSON |
| 界面筛选 | 结果页可切换「全部 / 仅看有提示」，快速定位需要人工核对的条目 |

## 2. 怎么用

### Web 工作台（推荐）

1. 打开 `/#/refs`（侧边栏「写作与格式 → 参考文献工坊」或首页底部工具卡），**无需登录**。
2. 选择「粘贴文本」或「上传论文 / 文件」；点击「载入示例」可以先看效果。
3. 点击「开始整理参考文献」，查看统计卡、需要优先核对的问题与规范化文献列表。
4. 逐条核对带标签的条目，点击「复制」或「复制全部」；也可以下载 Word 文档继续批注修改。

### CLI

```bash
# 粘贴文本（或 --text 传入）
paperforge refs --text "[1] 张伟, 刘洋. 数字经济背景下县域电商发展路径研究[J]. 商业经济研究, 2023, 42(8): 112-115."

# 整理论文的「参考文献」章节，导出规范文本 / JSON / Word 清单
paperforge refs 我的论文.docx --md refs.md --json refs.json --docx refs.docx
```

- `paperforge refs <file>` 或 `paperforge refs --text "..."`；默认打印终端摘要与整理文本。
- 常用参数：`--docx out.docx`、`--md out.md`、`--json out.json`、`--json-stdout`、`--no-disclaimer`。

### HTTP API（公开，无需令牌）

```bash
# 粘贴文本
curl -s -X POST http://127.0.0.1:8000/api/tools/references \
  -H 'Content-Type: application/json' \
  -d '{"text":"[1] 王明. 农村物流基础设施对农产品上行的影响. 农业经济问题, 2021, 43(5): 88-96.","format":"json"}'

# 上传论文或文献文件（自动抽取「参考文献」章节）
curl -s -X POST http://127.0.0.1:8000/api/tools/references/upload \
  -F "file=@我的论文.docx" -F "format=docx" -o paperforge-references.docx
```

- `POST /api/tools/references`：JSON `{ text: string, format?: "json" | "md" | "markdown" | "docx" }`；错误码 `text_required`（400）、`text_too_long`（413）。
- `POST /api/tools/references/upload`：`multipart/form-data`，字段 `file`（文件）或 `text`（文本）二选一，可选 `format`；错误码 `file_required`（400）、`empty_file`（400）、`file_too_large`（413）、`document_parse_error`（422）、`text_too_long`（413）。
- 返回结构 `ReferencesReport`：`engineVersion / source / text / stats / entries / duplicates / numberingIssues / issues / formattedText / markdown / disclaimer`。
- `source` 含 `mode`（`text` 或 `document`）、脱敏后的 `fileName` 与格式；只在内存中整理，不写数据库、不建任务、不进日志正文。

### JavaScript SDK

```js
const pf = new PaperForge.PaperForgeClient({ baseUrl: location.origin });

// 粘贴文本 → ReferencesReport
const report = await pf.formatReferences('[1] 王明. 农村物流……2021, 43(5): 88-96.', { format: 'json' });
console.log(report.stats.total, report.issues);

// 直接下载规范化 Word 清单
const doc = await pf.formatReferences(text, { format: 'docx' });
PaperForge.saveBlob(doc.blob, doc.filename);

// 上传论文文件（抽取参考文献章节）并返回 Word 清单
const fromFile = await pf.referencesFromFile(fileInput.files[0], { format: 'docx', fileName: '我的论文.docx' });
PaperForge.saveBlob(fromFile.blob, fromFile.filename);
```

类型声明见 [`sdk/paperforge-api.d.ts`](../sdk/paperforge-api.d.ts)（`ReferencesReport`、`ReferenceEntry`、`ReferenceIssue` 等）。

## 3. 报告字段

| 字段 | 说明 |
| --- | --- |
| `engineVersion` | 当前 `references-1.0` |
| `source` | 输入来源：`mode`（`text` / `document`）、`fileName?`（脱敏）、`format?` |
| `text` | 实际参与整理的原始文本（前端仅用于「重新整理」，不保存） |
| `stats` | `total` 总条数、`normalizedCount` 已规范化、`typeInferredCount` 自动补全类型、`missingYearCount`、`missingAuthorCount`、`missingTitleCount`、`missingSourceCount`、`duplicateCount`、`issueCount`、`autoFixedCount` |
| `entries[]` | 逐条结果：`index`、`number`（新编号）、`originalNumber`、`authors`、`title`、`typeCode` / `typeLabel` / `typeMarker`、`typeInferred`、`year`、`source`、`volume`、`issue`、`pages`、`doi`、`url`、`raw`、`normalized`（规范后的整条文本）、`duplicateOf?`、`issues[]`（`code / message / severity`） |
| `duplicates[]` | 重复条目组：`signature`、`indices[]`、`numbers[]`、`reason` |
| `numberingIssues[]` | 编号问题：`type`（`duplicate / gap / mixed_style`）、`message`、`numbers[]` 等 |
| `issues[]` | 全局需优先核对的问题（带 `severity / code / message / sample?`） |
| `formattedText` | 按 `[1]`… 重新编号后的规范文献列表纯文本 |
| `markdown` | 完整 Markdown 报告 |
| `disclaimer` | 使用边界说明 |

## 4. 隐私与边界

- **不落盘**：文本与文件仅在请求内存中解析整理，不写数据库、不写临时文件、不建检测任务或订单。
- **文件名脱敏**：文件模式只返回脱敏后的文件名；不上传第三方服务。
- **人工核对**：类型推断、作者/题名拆分、英文作者缩写与特殊文献（专利、标准、电子资源日期）仍依赖规则，结果中带「请核对」标记的条目需要结合学校规范和原始文献确认。
- **不替代检索**：本工具不做数据库检索、不验证文献是否真实存在、不生成虚假参考文献。
- **不替代查重**：整理结果不会更新论文正文的 `[n]` 引用编号，请按新编号同步修改正文并在论文体检中再次核对。

## 5. 测试

- `tests/test_references.py`（5 项）：规范化与类型推断/重新编号、缺项提示与 URL 保护、从 `.docx` 抽取参考文献并导出 Word、公开 API 文本/文件/Markdown/Word 与错误分支、CLI 文本与文件入口。
- SDK：`node --test sdk/paperforge-api.test.mjs` 覆盖 `formatReferences` / `referencesFromFile`。
- 全量：`python -m pytest tests -q`（88 项）。
