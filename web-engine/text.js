/* PaperForge Web Engine · text.js
 * 与 paperforge/text.py 同口径的文本工具（零依赖、同构：浏览器 / Node / Worker）。
 * 隐私约定：只在内存里处理，不落盘、不外发。
 */

export const ALLOWED_EXTENSIONS = [".docx", ".txt", ".md"];
export const DEFAULT_MAX_BYTES = 30 * 1024 * 1024;
export const MAX_TEXT_CHARS = 2000000;

const CHINESE_RE = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/g;
const WORD_TOKEN_RE = /[A-Za-z0-9]+(?:[._\-'][A-Za-z0-9]+)*/g;

const CITATION_RE = new RegExp(
  "(\\[\\d+(?:\\s*[-–,，]\\s*\\d+)*\\]|［\\d+(?:\\s*[-–,，]\\s*\\d+)*］|" +
  "[（(][^（）()]{0,36}(?:19|20)\\d{2}[a-z]?[^（）()]{0,18}[）)]|\\[\\d{1,3}\\])"
);
const QUOTE_RE = /[“"『「][^”"』」]{4,}[”"』」]/;

export class DocumentParseError extends Error {}

export function normalizeLineEndings(text) {
  let t = String(text == null ? "" : text).replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  t = t.replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/g, "");
  t = t.replace(/[ \t\u00a0]+\n/g, "\n");
  t = t.replace(/\n{3,}/g, "\n\n");
  return t.trim();
}

export function splitParagraphs(text) {
  return String(text || "")
    .split(/\n+/)
    .map((p) => p.replace(/[ \t\u3000]+/g, " ").trim())
    .filter(Boolean);
}

/* 字数口径对齐 Word「字数」：汉字 1 个计 1，英文/数字词 1 个计 1。 */
export function countWords(text) {
  const s = String(text || "");
  const chinese = (s.match(CHINESE_RE) || []).length;
  const latin = (s.match(WORD_TOKEN_RE) || []).length;
  return { wordCount: chinese + latin, chinese, latin };
}

export function maskFilename(filename) {
  const original = String(filename == null ? "" : filename).trim();
  const raw = original.replace(/\\/g, "/").split("/").pop().trim();
  if (!raw) return "document";
  const dot = raw.lastIndexOf(".");
  let stem = dot > 0 ? raw.slice(0, dot) : raw;
  let ext = dot > 0 ? raw.slice(dot).toLowerCase() : "";
  if (!ALLOWED_EXTENSIONS.includes(ext)) ext = "";
  stem = stem.replace(/[^A-Za-z0-9\u4e00-\u9fff_-]/g, "");
  if (!stem) return "document" + ext;
  const keep = stem.length > 2 ? stem.slice(0, 2) : stem.slice(0, 1);
  return keep + "***" + ext;
}

export function extractTitleHint(paragraphs) {
  for (const p of paragraphs || []) {
    const t = String(p).trim();
    if (t.length >= 4 && t.length <= 80 && !/^(摘\s*要|abstract|目\s*录|关键词|key\s*words)/i.test(t)) {
      if (!/(大学|学院|毕业论文|本科|学位论文)/.test(t) || t.length > 12) return t;
    }
  }
  return "";
}

/* 规范化：保留中英文数字、转小写、去空白与标点，同时保留回原文字符的下标映射。 */
export function normalizeForMatch(text) {
  const s = String(text || "");
  const chars = [];
  const indexMap = [];
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    const normed = ch.normalize("NFKC");
    for (const sub of normed) {
      if (/[\p{L}\p{N}]/u.test(sub)) {
        chars.push(sub.toLowerCase());
        indexMap.push(i);
      }
    }
  }
  return { original: s, norm: chars.join(""), indexMap };
}

export function origSpan(normObj, start, end) {
  const map = normObj.indexMap || [];
  if (!map.length || start >= map.length) return [0, 0];
  const s = Math.max(0, start);
  const e = Math.min(map.length, end);
  if (e <= s) return [0, 0];
  return [map[s], map[e - 1] + 1];
}

export function makeExcerpt(text, start, end, context = 32, maxLen = 260) {
  const s0 = String(text || "");
  let s = Math.max(0, start - context);
  let e = Math.min(s0.length, end + context);
  if (e - s > maxLen) {
    let core = s0.slice(start, end);
    if (core.length >= maxLen) {
      const excerpt = core.slice(0, maxLen);
      return { excerpt, hStart: 0, hEnd: excerpt.length };
    }
    const left = Math.max(0, Math.floor((maxLen - core.length) / 2));
    s = Math.max(s, start - left);
    e = Math.min(s0.length, s + maxLen);
  }
  let excerpt = s0.slice(s, e);
  let hStart = Math.max(0, start - s);
  let hEnd = Math.min(excerpt.length, end - s);
  const leading = excerpt.length - excerpt.replace(/^\s+/, "").length;
  if (leading) {
    excerpt = excerpt.slice(leading);
    hStart = Math.max(0, hStart - leading);
    hEnd = Math.max(0, hEnd - leading);
  }
  const trailing = excerpt.length - excerpt.replace(/\s+$/, "").length;
  if (trailing) {
    excerpt = excerpt.slice(0, excerpt.length - trailing);
    hEnd = Math.min(excerpt.length, hEnd);
  }
  if (hEnd <= hStart) hEnd = Math.min(excerpt.length, hStart + 1);
  return { excerpt, hStart, hEnd };
}

/* 估算引用率：命中内容落在引号或规范引用标注内的字符占比（启发式，非官方口径）。 */
export function estimateCitationRate(fragments) {
  let total = 0;
  let cited = 0;
  for (const frag of fragments || []) {
    const excerpt = frag.excerpt || "";
    const start = Number(frag.matchStart || 0);
    const end = Number(frag.matchEnd || 0);
    const length = Math.max(1, end - start);
    total += length;
    const matched = excerpt.slice(start, end);
    if (CITATION_RE.test(matched) || QUOTE_RE.test(excerpt)) { cited += length; continue; }
    const window = excerpt.slice(Math.max(0, start - 24), Math.min(excerpt.length, end + 24));
    if (CITATION_RE.test(window) || QUOTE_RE.test(window)) cited += length;
  }
  if (total === 0) return 0;
  return Math.round(Math.min(100, (cited / total) * 100) * 10) / 10;
}

export function safeTextPreview(text, limit = 120) {
  return String(text || "").replace(/\s+/g, " ").trim().slice(0, limit);
}

/* 纯文本解码：UTF-16 BOM 优先，然后 utf-8 / gb18030 尝试（浏览器 TextDecoder 支持 gb18030）。 */
export function decodeText(bytes) {
  const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  if (u8.length >= 2 && ((u8[0] === 0xff && u8[1] === 0xfe) || (u8[0] === 0xfe && u8[1] === 0xff))) {
    return new TextDecoder("utf-16").decode(u8);
  }
  const sample = u8.subarray(0, 8192);
  for (let i = 0; i < sample.length; i++) {
    if (sample[i] === 0) throw new DocumentParseError("文本文件包含二进制内容，请上传 UTF-8 / GB18030 编码的纯文本");
  }
  for (const enc of ["utf-8", "gb18030", "big5"]) {
    try {
      return new TextDecoder(enc, { fatal: true }).decode(u8);
    } catch (e) { /* try next */ }
  }
  throw new DocumentParseError("文本文件编码无法识别，请使用 UTF-8 或 GB18030 编码");
}

export function assembleDocument(rawText, filename) {
  const text = normalizeLineEndings(rawText);
  const paragraphs = splitParagraphs(text);
  if (!/\S/.test(text)) throw new DocumentParseError("文档中没有可检测的文本内容");
  if (text.length > MAX_TEXT_CHARS) throw new DocumentParseError("文档字数超过系统上限（约 200 万字）");
  const { wordCount, chinese, latin } = countWords(text);
  if (wordCount === 0) throw new DocumentParseError("文档中没有可计费的有效文字");
  const ext = (String(filename || "").match(/\.[A-Za-z0-9]+$/) || [""])[0].toLowerCase();
  return {
    text,
    paragraphs,
    charCount: text.length,
    charCountNoSpace: text.replace(/\s/g, "").length,
    wordCount,
    chineseChars: chinese,
    latinTokens: latin,
    sourceFormat: ext === ".md" ? "markdown" : ext === ".txt" ? "txt" : "docx",
    titleHint: extractTitleHint(paragraphs),
    warnings: [],
  };
}
