/* PaperForge Web Engine · report.js —— 把一次检测结果渲染成 Markdown
 * 用途：邮件报告（Resend）、导出、分享链接里的纯文本版本。
 * 只做格式化，不重新计算任何指标；数据来源是 runCheck / check / preflightText 的结果。
 */

const fmt = (n) => (n == null ? "—" : String(n));

function escCell(s) {
  return String(s == null ? "" : s).replace(/\|/g, "\\|").replace(/\n+/g, " ");
}

export function renderReportMarkdown(report, opts = {}) {
  const r = report || {};
  const merged = r.merged || null;
  const lib = r.library || null;
  const pf = r.preflight || null;
  const doc = r.document || {};
  const title = opts.title || doc.titleHint || "论文检测报告";
  const lines = [];

  lines.push(`# ${title}`);
  lines.push("");
  lines.push(`- 生成时间：${opts.generatedAt || new Date().toISOString()}`);
  lines.push(`- 引擎版本：${r.engineVersion || "—"}`);
  if (doc.wordCount != null || doc.charCount != null) {
    lines.push(`- 字数 ${fmt(doc.wordCount)} · 字符 ${fmt(doc.charCount)} · 段落 ${fmt(doc.paragraphCount)}`);
  }
  lines.push("");

  if (merged && merged.headline) {
    lines.push(`**结论：${merged.headline}**`);
    lines.push("");
  }

  if (lib) {
    lines.push("## 一、相似度");
    lines.push("");
    lines.push(`- 重复率：**${fmt(lib.similarity)}%**（命中 ${fmt(lib.matchedChars)} 字 / 全文 ${fmt(lib.totalChars)} 字）`);
    if (lib.quota) {
      lines.push(`- 引用豁免：${fmt(lib.quota.exemptChars)} 字（${fmt(lib.quota.exemptRate)}%）`);
      lines.push(`- 扣除引用后：**${fmt(lib.quota.similarityExcludingQuotes)}%**`);
    }
    if (lib.note) lines.push(`- 说明：${lib.note}`);
    lines.push("");
    const srcs = lib.sources || [];
    if (srcs.length) {
      lines.push("| 来源 | 相似度 | 命中字数 |");
      lines.push("| --- | --- | --- |");
      for (const s of srcs.slice(0, 10)) {
        lines.push(`| ${escCell(s.title || s.id)} | ${fmt(s.similarity)}% | ${fmt(s.matchedChars)} |`);
      }
      lines.push("");
    }
    const paras = (lib.paragraphs && lib.paragraphs.length ? lib.paragraphs : (merged && merged.paragraphs) || []);
    if (paras.length) {
      lines.push("### 段落对齐");
      lines.push("");
      lines.push("| 段落 | 相似度 | 命中来源 | 摘要 |");
      lines.push("| --- | --- | --- | --- |");
      for (const p of paras.slice(0, 10)) {
        lines.push(`| 第 ${Number(p.paragraphIndex) + 1} 段 | ${fmt(p.similarity)}% | ${escCell(p.sourceTitle || p.sourceId)} | ${escCell(String(p.preview || "").slice(0, 40))} |`);
      }
      lines.push("");
    }
  }

  if (pf) {
    lines.push("## 二、规范性体检");
    lines.push("");
    lines.push(`- 综合得分：**${fmt(pf.score)}/100**（${pf.grade || "—"}）`);
    for (const d of pf.dimensions || []) {
      lines.push(`- ${d.label}：${fmt(d.score)}/${fmt(d.max)}（${d.summary || ""}）`);
    }
    const missing = (pf.structure && pf.structure.missing) || [];
    if (missing.length) {
      lines.push("");
      lines.push("**缺少的章节**：" + missing.map((m) => m.label + (m.required ? "（必需）" : "（可选）")).join("、"));
    }
    const acts = (pf.actions || []).slice(0, 10);
    if (acts.length) {
      lines.push("");
      lines.push("**建议处理**：");
      acts.forEach((a, i) => lines.push(`${i + 1}. [${a.severity || "medium"}] ${a.title ? a.title + "：" : ""}${a.detail || ""}`));
    }
    lines.push("");
  }

  if (r.aigc) {
    lines.push("## 三、AIGC 疑似度（参考）");
    lines.push("");
    lines.push(`- 参考分：${fmt(r.aigc.score)}（${r.aigc.bandLabel || ""}）`);
    if (r.aigc.summary) lines.push(`- ${r.aigc.summary}`);
    lines.push("");
  }

  const issues = (merged && merged.issues) || [];
  if (issues.length) {
    lines.push("## 四、优先处理清单");
    lines.push("");
    issues.slice(0, 12).forEach((it, i) => lines.push(`${i + 1}. [${it.severity}] ${it.text}`));
    lines.push("");
  }

  lines.push("---");
  lines.push("");
  lines.push(String(opts.disclaimer || pf && pf.disclaimer || "本报告由 PaperForge 本地引擎生成，用于提交前自查，不替代学校审查或正式查重结论。"));
  return lines.join("\n");
}

export default renderReportMarkdown;