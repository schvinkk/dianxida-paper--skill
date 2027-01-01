/* PaperForge Web Engine · index.js
 * 统一入口：浏览器 / Node / Cloudflare Worker 共用（零依赖、纯内存）。
 * 与 paperforge Python 引擎同算法同口径，便于网站把查重预检放到前端/边缘节点。
 */

export * from "./text.js";
export * from "./similarity.js";
export * from "./aigc.js";
export * from "./rewrite.js";
export * from "./docx.js";
export * from "./format.js";
export * from "./preflight.js";
export * from "./report.js";

import { SimilarityEngine } from "./similarity.js";
import { detectHeuristic } from "./aigc.js";
import { assembleDocument, normalizeForMatch, makeExcerpt, estimateCitationRate } from "./text.js";
import { preflightText } from "./preflight.js";

export const ENGINE_VERSION = "web-engine-1.1.0";

/* 一次跑完：文本特征（字数/段落）+ 自建库互查（可选）+ AIGC 预检（可选）。 */

/* 把「查重」与「体检」合成一个总览：
   - 重复率（含扣除引用后的值）
   - 规范分与四维度
   - 两者都提出的问题清单（去重、按严重度排序）
   纯计算，不改动原有字段，UI 可选择只用 merged。 */
export function mergeReport(report) {
  const out = report || {};
  const lib = out.library || (out.horizontal && out.horizontal.overall ? out.horizontal.overall : null);
  const sim = lib && typeof lib.similarity === "number" ? lib.similarity : null;
  const quota = lib && lib.quota ? lib.quota : null;
  const pf = out.preflight || null;
  const issues = [];
  if (lib && Array.isArray(lib.sources)) {
    for (const s of lib.sources.slice(0, 5)) {
      if (s.similarity >= 40) issues.push({ severity: s.similarity >= 70 ? "high" : "medium", source: "similarity", text: `与《${s.title || s.id}》相似 ${s.similarity}%（约 ${s.matchedChars} 字）` });
    }
  }
  if (pf && Array.isArray(pf.actions)) {
    for (const a of pf.actions) issues.push({ severity: a.severity || "medium", source: "preflight", text: (a.title ? a.title + "：" : "") + (a.detail || "") });
  }
  const rank = { high: 0, medium: 1, low: 2 };
  issues.sort((a, b) => (rank[a.severity] ?? 3) - (rank[b.severity] ?? 3));
  return {
    similarity: sim,
    similarityExcludingQuotes: quota ? quota.similarityExcludingQuotes : null,
    exemptRate: quota ? quota.exemptRate : null,
    score: pf ? pf.score : null,
    grade: pf ? pf.grade : null,
    dimensions: pf ? pf.dimensions : [],
    paragraphs: lib && lib.paragraphs ? lib.paragraphs.slice(0, 10) : [],
    issues: issues.slice(0, 15),
    headline: sim == null && !pf ? "" : [
      sim == null ? "" : `重复率 ${sim}%` + (quota && quota.exemptRate ? `（引用豁免 ${quota.exemptRate}%）` : ""),
      pf ? `规范 ${pf.score}/100（${pf.grade}）` : "",
    ].filter(Boolean).join(" · "),
  };
}

export function runCheck({ text, filename = "document.txt", library = null, horizontal = null, aigc = true, preflight = false, paragraphs = null, k = 13 } = {}) {
  const doc = assembleDocument(text, filename);
  const engine = new SimilarityEngine(k);
  const out = {
    engineVersion: ENGINE_VERSION,
    document: {
      charCount: doc.charCount,
      charCountNoSpace: doc.charCountNoSpace,
      wordCount: doc.wordCount,
      chineseChars: doc.chineseChars,
      latinTokens: doc.latinTokens,
      paragraphCount: doc.paragraphs.length,
      titleHint: doc.titleHint,
      sourceFormat: doc.sourceFormat,
    },
  };
  if (library) out.library = engine.againstLibrary(doc.text, library, { paragraphs: paragraphs || doc.paragraphs });
  if (horizontal) out.horizontal = engine.horizontalCheck(horizontal);
  if (aigc) out.aigc = detectHeuristic(doc.text);
  /* 体检可以跟着同一次检测一起跑：结构/引用/行文/规范 + 相似度，
     前端一份报告就能同时给「重复率」和「规范性得分」，不用用户传两次文件。 */
  if (preflight) {
    out.preflight = preflightText(doc.text, paragraphs || doc.paragraphs, { wordCount: doc.wordCount, titleHint: doc.titleHint });
    out.merged = mergeReport(out);
  }
  return out;
}

export const _internal = { normalizeForMatch, makeExcerpt, estimateCitationRate };
