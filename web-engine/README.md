# PaperForge Web Engine（浏览器 / 边缘端引擎）

Python 版 `paperforge/` 核心算法的零依赖 JavaScript 同构实现：同一套算法跑在浏览器（离线、原文不出本机）、Node.js 和 Cloudflare Worker 上，供网站在**不部署 Python 后端**的情况下也能提供查重预检、AIGC 预检与辅助改写。

| 文件 | 对应 Python | 能力 |
| --- | --- | --- |
| `text.js` | `text.py` | 文本规范化（含回原文字符索引映射）、字数口径（对齐 Word）、段落切分、命中摘录、引用率估算、文件名脱敏、编码解码（UTF-8 / UTF-16 / GB18030 / Big5） |
| `similarity.js` | `similarity.py` | 字符 n-gram（默认 k=13，最小命中 16 字）指纹 + 区间合并 + 覆盖率；自建库纵向互查、批次横向互查 |
| `aigc.js` | `aigc.py` | 本地可解释启发式 2.0：模板句式、连接词密度、句长 CV / burstiness、词汇丰富度、段落均匀度、证据密度等 9 类信号 |
| `rewrite.js` | `rewrite.py` | 本地规则改写（light / balanced / deep），保护引号内容、引用标注、数字带单位、网址邮箱、英文术语与公式 |
| `docx.js` | `text.py` 的 docx 部分 | `.docx` 正文提取（ZIP + `DecompressionStream('deflate-raw')`，含压缩炸弹防护）与最小 `.docx` 生成（用于报告导出） |
| `format.js` | `formatting/formatter.py`（部分） | **学校规则排版**：题名/章/节/小节/正文/题注/参考文献识别 + 字体字号行距缩进页边距套用；只改格式，排完逐段校验文字未变 |

## 与 Python 版的差异（有意为之）

- 指纹哈希由 `blake2b-64` 换成 64 位 FNV-1a：浏览器没有同步的 BLAKE2，且哈希只在同一引擎内自比，算法结论一致。
- 不包含 PDF 解析（浏览器端 PDF 文本提取质量差且体积大）：网页端建议上传 `.docx` 或直接粘贴文本。
- 不包含外部 AIGC 检测、PaperPass 代理、LLM 润色（这些需要服务端密钥）。

## 用法

```js
import { runCheck, rewriteTextLocal, extractDocxParagraphs } from "./web-engine/index.js";

// 1) 读 .docx 正文（浏览器里用 File.arrayBuffer() 得到的 Uint8Array）
const paragraphs = await extractDocxParagraphs(new Uint8Array(buf));

// 2) 自建库互查 + AIGC 预检
const out = runCheck({
  text: paragraphs.join("\n"),
  filename: "论文.docx",
  library: [{ id: "d1", title: "2022 届论文", text: "库内文本……" }],
});
console.log(out.library.similarity, out.library.fragments, out.aigc.score);

// 3) 辅助改写
const rw = rewriteTextLocal(text, "balanced");
console.log(rw.rewrittenText, rw.changesCount);
```

Cloudflare Worker 里同样可以 `import`（注意 Worker 端不支持 `DecompressionStream` 以外的 Node API，本包均未使用）。

## 测试

```bash
node --test web-engine/test/engine.test.mjs    # 17 项
```

## 边界与合规

- 检测结果是**提交前自查参考**，不等同于学校或任何官方检测机构结论。
- 不接知网，不提供“AI 代写”，不承诺“保证通过查重 / 降低 AI 率”。
- 所有解析与比对都在调用方内存中完成，本包不发起任何网络请求。


## 学校规则排版（`format.js`）

```js
import { applySchoolRules } from "./web-engine/index.js";
const res = await applySchoolRules(new Uint8Array(buf), "dxat"); // dxat | generic
// res.bytes 新 docx；res.counts 识别到的题名/章/节/小节/正文/题注/参考文献；res.textUnchanged 恒为 true
```

- 只改格式：字体、字号、行距、首行缩进、对齐、标题层级（带 `outlineLvl`，Word 目录认）、页面设置；
- 其余 zip 条目（图片、样式、关系）原样搬运；**排完会抽一次正文逐段比对，不一致直接抛错、不输出**；
- 局限：不生成封面/页眉页脚/目录域，不外接样式表；表格内段落按同样规则处理。
