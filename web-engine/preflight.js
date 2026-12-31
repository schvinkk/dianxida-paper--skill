/* PaperForge Web Engine · preflight.js —— 论文体检（结构与规范，本地纯计算）
 * 对应 Python 版 paperforge/preflight.py（体检 2.0）的核心检查：
 *   结构 40 分 / 引用 25 分 / 行文 20 分 / 学术规范 15 分，满分 100。
 * 不联网、不读外部库；结果只是提交前自查参考。
 */

export const PREFLIGHT_VERSION = "preflight-2.0-web";

const SECTION_SPECS = [
  { key: "abstract", label: "摘要", aliases: ["摘要", "中文摘要", "abstract"], required: true, hint: "用 200–400 字交代研究背景、方法、主要发现与结论。" },
  { key: "keywords", label: "关键词", aliases: ["关键词", "关键字", "keywords"], required: true, hint: "给出 3–5 个能概括研究对象、方法和主题的关键词。" },
  { key: "intro", label: "绪论 / 引言", aliases: ["绪论", "引言", "前言", "导论", "introduction"], required: true, hint: "说明研究背景、问题意识、研究意义与本文要解决的问题。" },
  { key: "literature_review", label: "文献综述", aliases: ["文献综述", "文献回顾", "研究综述", "国内外研究现状", "研究现状", "related work", "literature review"], required: false, hint: "按主题梳理已有研究，指出分歧与不足。" },
  { key: "methods", label: "研究方法", aliases: ["研究方法", "研究设计", "研究内容与方法", "数据与方法", "资料与方法", "材料与方法", "研究框架", "methodology", "methods"], required: true, hint: "写清研究对象、数据来源、样本选择、分析方法和局限。" },
  { key: "results", label: "结果与分析", aliases: ["结果与分析", "结果分析", "研究结果", "实证分析", "实验结果", "数据分析", "案例分析", "调查结果", "结果", "results", "findings"], required: true, hint: "用图表和文字呈现核心结果，避免只堆数据不作解释。" },
  { key: "discussion", label: "讨论", aliases: ["讨论", "结果讨论", "结果与讨论", "分析与讨论", "讨论与启示", "discussion"], required: false, hint: "把结果放回文献脉络中解释，说明贡献与边界。" },
  { key: "conclusion", label: "结论", aliases: ["结论", "结语", "研究结论", "结论与展望", "总结与展望", "结论与建议", "总结", "conclusion"], required: true, hint: "回答研究问题，概括主要结论、不足与后续方向。" },
  { key: "references", label: "参考文献", aliases: ["参考文献", "主要参考文献", "references", "bibliography"], required: true, hint: "补齐参考文献表，并核对正文引用与文献条目一一对应。" },
  { key: "acknowledgment", label: "致谢", aliases: ["致谢", "致谢词", "acknowledgements", "acknowledgments", "acknowledgement"], required: false, hint: "可简要感谢导师、同学与家人的帮助。" },
];

const TYPE_MARKER_RE = /\[(?:J|M|D|C|N|R|S|P|A|G|Z|DB|EB|CP)(?:\/OL)?\]/;
const YEAR_RE = /(?:19|20)\d{2}/;
const NUMBERED_REF_RE = /^\s*\[(\d{1,4})\]\s*(.+)$/;
const NUMERIC_REF_RE = /^\s*(\d{1,4})[.、．]\s+(.+)$/;
const CITATION_RE = /\[(\d{1,3}(?:\s*[-–—~,，]\s*\d{1,3})*)\]/g;
const PLACEHOLDER_RE = /(此处(?:填写|展开|补充|添加|完善|插入)|待补充|待完善|TODO|TBD|Lorem\s+ipsum|（\s*略\s*）|\(\s*略\s*\)|请在此处)/i;
const EMPTY_BRACKET_RE = /【\s*】|\[\s*\]|（\s*）/g;
const FIG_RE = /^\s*图\s*(\d+(?:[-.]\d+)?)/;
const TAB_RE = /^\s*表\s*(\d+(?:[-.]\d+)?)/;
const NUMBERING_PREFIX_RE = /^\s*(?:第\s*[一二三四五六七八九十\d]+\s*[章节]|\d+(?:\.\d+)*\s*)/;

const round1 = (x) => Math.round(x * 10) / 10;

function gradeOf(score) {
  if (score >= 85) return "规范良好";
  if (score >= 70) return "基本规范";
  if (score >= 55) return "需要完善";
  return "重点修改";
}

function stripLead(p) { return String(p || "").replace(/^[\s\d.、．)）(（]+/, "").trim(); }

function matchAlias(text, aliases) {
  const t = stripLead(text).toLowerCase();
  if (t.length > 40) return false;
  for (const a of aliases) {
    const al = a.toLowerCase();
    if (t === al) return true;
    if (t.startsWith(al) && t.length <= al.length + 12) return true;
  }
  return false;
}

function detectSections(paras) {
  const detected = {};
  for (let i = 0; i < paras.length; i++) {
    for (const spec of SECTION_SPECS) {
      if (detected[spec.key]) continue;
      if (matchAlias(paras[i], spec.aliases)) detected[spec.key] = { index: i, title: paras[i].slice(0, 40) };
    }
  }
  return detected;
}

function expandCitations(text) {
  const out = [];
  let m;
  CITATION_RE.lastIndex = 0;
  while ((m = CITATION_RE.exec(text)) !== null) {
    const body = m[1];
    const parts = body.split(/[,，]/).map((s) => s.trim()).filter(Boolean);
    for (const part of parts) {
      const range = part.split(/[-–—~]/).map((x) => Number(x.trim()));
      if (range.length === 2 && range[0] > 0 && range[1] >= range[0] && range[1] - range[0] < 60) {
        for (let n = range[0]; n <= range[1]; n++) out.push(n);
      } else if (range.length === 1 && range[0] > 0) {
        out.push(range[0]);
      }
    }
  }
  return out;
}

/* ---------------- 四个维度 ---------------- */

function analyzeStructure(paras, detected) {
  const issues = [];
  const present = SECTION_SPECS.filter((s) => detected[s.key]);
  const required = SECTION_SPECS.filter((s) => s.required);
  const optional = SECTION_SPECS.filter((s) => !s.required);
  const presentRequired = required.filter((s) => detected[s.key]).length;
  const presentOptional = optional.filter((s) => detected[s.key]).length;

  let points = 0;
  if (required.length) points += (28 * presentRequired) / required.length;
  if (optional.length) points += (6 * presentOptional) / optional.length;
  const headings = paras.filter((p) => p.length <= 40 && (matchAlias(p, SECTION_SPECS.flatMap((s) => s.aliases)) || NUMBERING_PREFIX_RE.test(p)));
  let outline = 0;
  if (headings.length >= 2) outline += 2;
  if (headings.length >= 5) outline += 2;
  if (headings.length && (headings.filter((h) => NUMBERING_PREFIX_RE.test(h)).length / headings.length >= 0.5 || presentRequired + presentOptional >= 6)) outline += 2;
  points += Math.min(6, outline);

  /* 摘要长度与关键词个数 */
  let abstractInfo = { found: false };
  if (detected.abstract) {
    const nextIdx = Math.min(...Object.values(detected).map((d) => d.index).filter((i) => i > detected.abstract.index).concat([paras.length]));
    const abText = paras.slice(detected.abstract.index + 1, nextIdx).join("");
    const chars = abText.replace(/\s/g, "").length;
    const isEnglish = !/[\u4e00-\u9fff]/.test(abText);
    abstractInfo = { found: true, chars, isEnglish, words: abText.split(/\s+/).filter(Boolean).length };
    if (!isEnglish && chars > 0 && chars < 150) { issues.push({ severity: "medium", code: "abstract_short", message: `摘要偏短（${chars} 字），一般 200–400 字。` }); }
    if (chars > 700) { issues.push({ severity: "low", code: "abstract_long", message: `摘要偏长（${chars} 字），建议压到 400 字上下。` }); }
  }
  let kwInfo = { found: false, count: 0 };
  if (detected.keywords) {
    const line = paras[detected.keywords.index] || "";
    const list = paras[detected.keywords.index + 1] || "";
    const text = /[:：]/.test(line) ? line.split(/[:：]/).slice(1).join(":") : list;
    const count = text.split(/[；;，,、\s]+/).filter((x) => x.length >= 2).length;
    kwInfo = { found: true, count };
    if (count < 3 || count > 6) issues.push({ severity: "low", code: "keywords_count", message: `关键词 ${count} 个，常见要求 3–5 个。` });
  }
  const penalty = issues.reduce((n, it) => n + (it.code === "abstract_short" ? 1.5 : it.code === "abstract_long" ? 0.5 : 1), 0);
  const score = round1(Math.max(0, Math.min(40, points - Math.min(6, penalty))));
  return {
    score, max: 40, presentCount: present.length, expectedCount: SECTION_SPECS.length,
    sections: SECTION_SPECS.map((s) => ({ key: s.key, label: s.label, required: s.required, found: !!detected[s.key], chars: 0 })),
    missing: SECTION_SPECS.filter((s) => !detected[s.key]).map((s) => ({ key: s.key, label: s.label, required: s.required, hint: s.hint })),
    headingCount: headings.length, abstract: abstractInfo, keywords: kwInfo, issues,
  };
}

function analyzeCitations(paras, allText, refIndex) {
  const issues = [];
  const refs = [];
  if (refIndex != null) {
    for (let i = refIndex + 1; i < paras.length; i++) {
      const p = paras[i];
      const m = NUMBERED_REF_RE.exec(p) || NUMERIC_REF_RE.exec(p);
      if (m) refs.push({ no: Number(m[1]), text: m[2] });
    }
  }
  const refNumbers = new Set(refs.map((r) => r.no));
  const bodyText = refIndex != null ? paras.slice(0, refIndex).join("\n") : allText;
  const cited = expandCitations(bodyText);
  const citedSet = new Set(cited);

  let score = 25;
  if (!refs.length) {
    issues.push({ severity: "high", code: "references_missing", message: refIndex == null ? "没有找到「参考文献」章节。" : "参考文献章节里没有识别到 [1] [2] 这样的条目。" });
    score = Math.min(score, 6);
  } else {
    const dangling = [...citedSet].filter((n) => !refNumbers.has(n));
    const uncited = refs.filter((r) => !citedSet.has(r.no));
    const noMarker = refs.filter((r) => !TYPE_MARKER_RE.test(r.text));
    const noYear = refs.filter((r) => !YEAR_RE.test(r.text));
    if (dangling.length) {
      issues.push({ severity: "high", code: "cited_but_missing", message: `正文引用了 ${dangling.slice(0, 6).join("、")}，但参考文献里没有对应条目。` });
      score -= Math.min(10, dangling.length * 2);
    }
    if (uncited.length) {
      issues.push({ severity: "medium", code: "reference_not_cited", message: `有 ${uncited.length} 条参考文献没在正文里被引用（如 ${uncited.slice(0, 4).map((r) => "[" + r.no + "]").join(" ")}）。` });
      score -= Math.min(6, uncited.length);
    }
    if (noMarker.length) {
      issues.push({ severity: "medium", code: "missing_type_marker", message: `有 ${noMarker.length} 条文献缺文献类型标识（[J]/[M]/[D] 等），如 [${noMarker[0].no}]。` });
      score -= Math.min(5, noMarker.length);
    }
    if (noYear.length) {
      issues.push({ severity: "low", code: "missing_year", message: `有 ${noYear.length} 条文献没有年份，如 [${noYear[0].no}]。` });
      score -= Math.min(3, noYear.length * 0.5);
    }
    const nos = refs.map((r) => r.no).sort((a, b) => a - b);
    const gap = nos.some((n, i) => i > 0 && n - nos[i - 1] > 1) || (nos.length && nos[0] !== 1);
    if (gap) { issues.push({ severity: "medium", code: "reference_number_gap", message: "参考文献编号不连续（有跳号或不是从 [1] 开始）。" }); score -= 3; }
    if (!cited.length) { issues.push({ severity: "high", code: "in_text_citations_missing", message: "正文里没有找到 [n] 形式的引用标注。" }); score -= 8; }
  }
  return {
    score: round1(Math.max(0, Math.min(25, score))), max: 25,
    referenceCount: refs.length, inTextCitationCount: cited.length, issues,
  };
}

function analyzeWriting(paras) {
  const issues = [];
  const body = paras.filter((p) => p.length >= 20);
  const lens = body.map((p) => p.replace(/\s/g, "").length);
  const avg = lens.length ? lens.reduce((a, b) => a + b, 0) / lens.length : 0;
  let score = 20;
  if (!body.length) { return { score: 0, max: 20, paragraphCount: 0, averageParagraphChars: 0, issues: [{ severity: "high", code: "empty_body", message: "没有识别到正文段落。" }] }; }
  const tooLong = lens.filter((n) => n > 800).length;
  if (tooLong) { issues.push({ severity: "low", code: "paragraph_too_long", message: `有 ${tooLong} 段超过 800 字，建议拆段。` }); score -= Math.min(3, tooLong); }
  if (avg < 60) { issues.push({ severity: "low", code: "paragraph_short", message: `平均段长 ${round1(avg)} 字，段落偏碎。` }); score -= 2; }
  return { score: round1(Math.max(0, score)), max: 20, paragraphCount: body.length, averageParagraphChars: round1(avg), issues };
}

function analyzeCompliance(paras) {
  const issues = [];
  const allText = paras.join("\n");
  const found = [];
  const re = new RegExp(PLACEHOLDER_RE.source, "gi");
  let m;
  while ((m = re.exec(allText)) !== null) found.push({ keyword: m[0], offset: m.index });
  const seen = new Map();
  let dup = 0;
  for (const p of paras) {
    if (p.replace(/\s/g, "").length < 40) continue;
    const k = p.replace(/\s/g, "");
    if (seen.has(k)) dup += 1; else seen.set(k, 1);
  }
  const emptyBrackets = (allText.match(EMPTY_BRACKET_RE) || []).length;
  if (found.length) issues.push({ severity: "high", code: "placeholder", message: `发现占位符 ${found.length} 处（如「${found[0].keyword}」），提交前务必替换。` });
  if (dup) issues.push({ severity: "medium", code: "duplicate_paragraph", message: `有 ${dup} 处完全重复的长段落，可能是误粘贴。` });
  if (emptyBrackets) issues.push({ severity: "medium", code: "empty_bracket", message: `有 ${emptyBrackets} 处空括号/空引用位。` });

  /* 图表题注编号连续性 */
  const figs = [], tabs2 = [];
  for (const p of paras) {
    let mm = FIG_RE.exec(p); if (mm) figs.push(mm[1]);
    mm = TAB_RE.exec(p); if (mm) tabs2.push(mm[1]);
  }
  const checkSeq = (list, label) => {
    const nums = list.map((x) => Number(x.split(/[-.]/)[0])).filter((n) => !isNaN(n));
    for (let i = 1; i < nums.length; i++) {
      if (nums[i] !== nums[i - 1] + 1 && nums[i] !== nums[i - 1]) {
        issues.push({ severity: "low", code: "figure_number_gap", message: `${label}编号可能不连续：${list.join("、")}。` });
        return;
      }
    }
  };
  checkSeq(figs, "图");
  checkSeq(tabs2, "表");

  let score = 15;
  score -= Math.min(8, found.length * 2);
  score -= Math.min(3, dup);
  score -= Math.min(2, emptyBrackets * 0.5);
  score -= Math.min(2, issues.filter((i) => i.code === "figure_number_gap").length * 2);
  return { score: round1(Math.max(0, score)), max: 15, placeholderHits: found.slice(0, 20), duplicateParagraphCount: dup, emptyBracketCount: emptyBrackets, figureCount: figs.length, tableCount: tabs2.length, issues };
}

/* ---------------- 入口 ---------------- */

export function preflightText(text, paragraphs, opts) {
  const o = opts || {};
  const src = String(text || "");
  let paras = (paragraphs && paragraphs.length ? paragraphs : src.split(/\n+/))
    .map((p) => String(p || "").replace(/\s+/g, " ").trim()).filter(Boolean);
  if (!paras.length && src.trim()) paras = [src.trim()];
  const allText = src || paras.join("\n");

  const detected = detectSections(paras);
  const structure = analyzeStructure(paras, detected);
  const citations = analyzeCitations(paras, allText, detected.references ? detected.references.index : null);
  const writing = analyzeWriting(paras);
  const compliance = analyzeCompliance(paras);

  const total = Math.max(0, Math.min(100, Math.round(structure.score + citations.score + writing.score + compliance.score)));
  const grade = gradeOf(total);

  const actions = [];
  for (const miss of structure.missing) {
    actions.push({ severity: miss.required ? "high" : "medium", title: (miss.required ? "补全「" : "考虑补充「") + miss.label + "」章节", detail: miss.hint });
  }
  for (const it of [...structure.issues, ...citations.issues, ...writing.issues, ...compliance.issues]) {
    actions.push({ severity: it.severity, title: it.code, detail: it.message });
  }

  return {
    engineVersion: PREFLIGHT_VERSION,
    generatedAt: new Date().toISOString(),
    file: {
      wordCount: o.wordCount != null ? o.wordCount : allText.replace(/\s/g, "").length,
      charCount: allText.length,
      paragraphCount: paras.length,
      titleHint: o.titleHint || "",
    },
    score: total,
    grade,
    summary: `综合得分 ${total}/100（${grade}）。结构 ${structure.score}/40、引用 ${citations.score}/25、行文 ${writing.score}/20、学术规范 ${compliance.score}/15。`,
    dimensions: [
      { key: "structure", label: "论文结构", score: structure.score, max: 40, summary: `识别到 ${structure.presentCount}/${structure.expectedCount} 个常见章节` },
      { key: "citations", label: "引用规范", score: citations.score, max: 25, summary: `${citations.referenceCount} 条参考文献 · ${citations.inTextCitationCount} 处引用标注` },
      { key: "writing", label: "行文规范", score: writing.score, max: 20, summary: `${writing.paragraphCount} 段 · 平均段长 ${writing.averageParagraphChars} 字` },
      { key: "compliance", label: "学术规范", score: compliance.score, max: 15, summary: compliance.placeholderHits.length ? "发现待清理的占位内容" : (compliance.duplicateParagraphCount ? "发现重复段落" : "未发现占位、重复或图表引用问题") },
    ],
    structure, citations, writing, compliance,
    actions: actions.slice(0, 20),
    disclaimer: "论文体检是本地启发式的结构与规范预检，不联网、不替代学校审查或正式查重结论，结果需人工复核。",
  };
}

export default preflightText;
