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

import { SimilarityEngine } from "./similarity.js";
import { detectHeuristic } from "./aigc.js";
import { assembleDocument, normalizeForMatch, makeExcerpt, estimateCitationRate } from "./text.js";

export const ENGINE_VERSION = "web-engine-1.0.0";

/* 一次跑完：文本特征（字数/段落）+ 自建库互查（可选）+ AIGC 预检（可选）。 */
export function runCheck({ text, filename = "document.txt", library = null, horizontal = null, aigc = true, k = 13 } = {}) {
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
  if (library) out.library = engine.againstLibrary(doc.text, library);
  if (horizontal) out.horizontal = engine.horizontalCheck(horizontal);
  if (aigc) out.aigc = detectHeuristic(doc.text);
  return out;
}

export const _internal = { normalizeForMatch, makeExcerpt, estimateCitationRate };
