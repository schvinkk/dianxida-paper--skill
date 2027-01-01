/* PaperForge Web Engine · similarity.js
 * 与 paperforge/similarity.py 同算法的字符 n-gram 指纹引擎：
 * 指纹集合 → 连续命中 → 区间合并 → 覆盖率；命中片段带原文偏移用于高亮。
 * 纯本地、确定性，不联网。
 */

import { normalizeForMatch, origSpan, makeExcerpt, estimateCitationRate } from "./text.js";

export const DEFAULT_K = 13;
export const DEFAULT_MIN_MATCH_CHARS = 16;
export const MAX_FRAGMENTS = 60;

const MASK64 = (1n << 64n) - 1n;
const FNV_OFFSET = 0xcbf29ce484222325n;
const FNV_PRIME = 0x100000001b3n;

/* 64 位 FNV-1a：比 Python 版 blake2b 轻，浏览器/Worker 零依赖；同版本内哈希只在本引擎自比，稳定即可。 */
function gramHash(str, from, k) {
  let h = FNV_OFFSET;
  for (let i = from; i < from + k; i++) {
    h ^= BigInt(str.charCodeAt(i));
    h = (h * FNV_PRIME) & MASK64;
  }
  return h;
}

export function gramHashes(norm, k) {
  const out = [];
  if (norm.length < k) return out;
  for (let i = 0; i <= norm.length - k; i++) out.push(gramHash(norm, i, k));
  return out;
}

function mergeIntervals(intervals, gap = 0) {
  if (!intervals.length) return [];
  const ordered = intervals.slice().sort((a, b) => (a[0] - b[0]) || (a[1] - b[1]));
  const merged = [[ordered[0][0], ordered[0][1]]];
  for (let i = 1; i < ordered.length; i++) {
    const [s, e] = ordered[i];
    const last = merged[merged.length - 1];
    if (s <= last[1] + gap) last[1] = Math.max(last[1], e);
    else merged.push([s, e]);
  }
  return merged;
}

function coveredLength(intervals) {
  let n = 0;
  for (const [s, e] of mergeIntervals(intervals)) n += Math.max(0, e - s);
  return n;
}

function overlap(aS, aE, bS, bE) {
  return Math.max(0, Math.min(aE, bE) - Math.max(aS, bS));
}


/* ---------------- 引用感知 ----------------
   直接引用（引号内）和「句子后面跟着 [n] 引用标注」都属于正常引用，不该算作重复。
   这里把它们标成「可豁免区间」，再算一个「扣除引用后的相似度」。 */
const QUOTE_PAIRS = [["\u201c", "\u201d"], ["\u300c", "\u300d"], ["\u300e", "\u300f"], ['"', '"'], ["\u2018", "\u2019"]];
const CITE_TAIL = /\[\d{1,3}(?:\s*[-\u2013\u2014~,\uff0c]\s*\d{1,3})*\]\s*$/;

export function citationSpans(text) {
  const src = String(text || "");
  const spans = [];
  for (const [open, close] of QUOTE_PAIRS) {
    let from = 0;
    while (true) {
      const i = src.indexOf(open, from);
      if (i < 0) break;
      const j = src.indexOf(close, i + 1);
      if (j < 0) break;
      if (j - i >= 12) spans.push([i, j + 1]);
      from = j + 1;
    }
  }
  /* 句末带 [n] 的句子（按中文句号/问号/感叹号切分） */
  const re = /[^\u3002\uff01\uff1f!?\n]+[\u3002\uff01\uff1f!?]?/g;
  let m;
  while ((m = re.exec(src)) !== null) {
    const piece = m[0];
    if (CITE_TAIL.test(piece.trim()) && piece.trim().length >= 12) spans.push([m.index, m.index + piece.length]);
  }
  spans.sort((a, b) => a[0] - b[0]);
  const merged = [];
  for (const [a, b] of spans) {
    if (merged.length && a <= merged[merged.length - 1][1]) merged[merged.length - 1][1] = Math.max(merged[merged.length - 1][1], b);
    else merged.push([a, b]);
  }
  return merged;
}

const round1 = (x) => Math.round(x * 10) / 10;

/* ---------------- SimHash（64 位）+ 汉明距离 ----------------
   用途：自建库条目多了以后，先用 SimHash 做一次「粗筛」，
   汉明距离过大的条目直接跳过逐字比对，降低长文互查的开销。
   这也是业界近重复检测的常规做法（google 的 simhash、MOSS 的 winnowing 同属一族）。 */
export function simhash64(text, k = 5) {
  const norm = String(text || "").replace(/\s+/g, "");
  if (norm.length < k) return 0n;
  const vec = new Int32Array(64);
  const n = norm.length - k + 1;
  for (let i = 0; i < n; i++) {
    const h = gramHash(norm, i, k);
    for (let b = 0; b < 64; b++) {
      const bit = (h >> BigInt(b)) & 1n;
      vec[b] += bit === 1n ? 1 : -1;
    }
  }
  let out = 0n;
  for (let b = 0; b < 64; b++) if (vec[b] > 0) out |= 1n << BigInt(b);
  return out;
}

export function hamming64(a, b) {
  let x = a ^ b;
  let count = 0;
  while (x) { count += Number(x & 1n); x >>= 1n; }
  return count;
}


/* ---------------- 库索引（SimHash 分桶） ----------------
   库里文档多到几百上千篇时，逐篇算指纹太慢；这里把 64 位 SimHash 切成 4 段 16 位，
   每段落一个桶，查询时取「任一段命中」的文档做候选，再交给逐字比对。
   漏检率很低（近似文档通常至少有一段相同），但比全表扫描快一个量级。 */
export const INDEX_BANDS = 4;
export const INDEX_BAND_BITS = 16;

export class LibraryIndex {
  constructor(docs = [], opts = {}) {
    this.bands = new Map();           // bandIndex -> Map(bandValue -> docIndex[])
    this.docs = [];
    this.noIndex = [];                // 太短、指纹不可靠的文档：查询时总是参与
    const k = Math.max(4, Number(opts.k) || 5);
    docs.forEach((doc) => {
      const norm = doc && doc.norm != null ? doc.norm : normalizeForMatch((doc && doc.text) || "").norm;
      const idx = this.docs.length;
      this.docs.push({ doc, norm });
      if (norm.length < 80) { this.noIndex.push(idx); return; }
      const h = simhash64(norm, k);
      for (let b = 0; b < INDEX_BANDS; b++) {
        const shift = BigInt(b * INDEX_BAND_BITS);
        const val = Number((h >> shift) & ((1n << BigInt(INDEX_BAND_BITS)) - 1n));
        if (!this.bands.has(b)) this.bands.set(b, new Map());
        const m = this.bands.get(b);
        if (!m.has(val)) m.set(val, []);
        m.get(val).push(idx);
      }
    });
  }

  get size() { return this.docs.length; }

  /* 返回候选文档（原 doc 对象数组）。
     查询太短（<20 字）时指纹不可靠，直接返回全部；桶里一个都没命中时也回退全量，宁慢不漏。 */
  candidates(queryText) {
    const norm = normalizeForMatch(queryText).norm;
    if (norm.length < 20) return this.docs.map((x) => x.doc);
    const h = simhash64(norm);
    const picked = new Set(this.noIndex);
    for (let b = 0; b < INDEX_BANDS; b++) {
      const shift = BigInt(b * INDEX_BAND_BITS);
      const val = Number((h >> shift) & ((1n << BigInt(INDEX_BAND_BITS)) - 1n));
      const m = this.bands.get(b);
      if (!m) continue;
      for (const idx of m.get(val) || []) picked.add(idx);
    }
    if (!picked.size) return this.docs.map((x) => x.doc);
    return [...picked].map((i) => this.docs[i].doc);
  }
}

export class SimilarityEngine {
  constructor(k = DEFAULT_K, minMatchChars = DEFAULT_MIN_MATCH_CHARS) {
    this.k = Math.max(6, Number(k) || DEFAULT_K);
    this.minMatchChars = Math.max(8, Number(minMatchChars) || DEFAULT_MIN_MATCH_CHARS);
  }

  /* query 规范化文本中命中 source 指纹的连续区间（左闭右开），已按 gap=4 合并。 */
  findRunsWithSet(qNorm, sourceGramSet) {
    const k = this.k;
    if (qNorm.length < k || sourceGramSet.size === 0) return [];
    const runs = [];
    let i = 0;
    let runStart = -1;
    const n = qNorm.length - k + 1;
    for (i = 0; i < n; i++) {
      const hit = sourceGramSet.has(gramHash(qNorm, i, k));
      if (hit && runStart < 0) runStart = i;
      if ((!hit || i === n - 1) && runStart >= 0) {
        const endIdx = hit ? i : i - 1;
        const start = runStart;
        const end = endIdx + k;
        if (end - start >= this.minMatchChars) runs.push([start, end]);
        runStart = -1;
      }
    }
    return mergeIntervals(runs, 4);
  }

  findRuns(qNorm, sourceNorm) {
    const k = this.k;
    if (qNorm.length < k || sourceNorm.length < k) return [];
    return this.findRunsWithSet(qNorm, new Set(gramHashes(sourceNorm, k)));
  }

  /* 段落级对齐：逐段找最相似的库内文档，输出「第 i 段 ↔ 某文档 相似 xx%」。 */
  alignParagraphs(queryParagraphs, sources, opts = {}) {
    const minChars = Math.max(12, Number(opts.minChars) || 20);
    const top = Math.max(1, Number(opts.top) || 12);
    const paras = (queryParagraphs || []).map((t, i) => ({ index: i, text: String(t || "").trim() })).filter((p) => p.text.length >= minChars);
    if (!paras.length || !sources || !sources.length) return [];
    const prepared = sources.map((src) => ({
      src,
      norm: src.norm != null ? src.norm : normalizeForMatch(src.text || "").norm,
      set: null,
    })).filter((x) => x.norm.length >= this.k);
    for (const item of prepared) item.set = new Set(gramHashes(item.norm, this.k));

    const rows = [];
    for (const para of paras) {
      const qNorm = normalizeForMatch(para.text).norm;
      if (qNorm.length < this.k) continue;
      let best = null;
      for (const item of prepared) {
        const runs = this.findRunsWithSet(qNorm, item.set);
        if (!runs.length) continue;
        const matched = coveredLength(runs);
        const sim = round1(Math.min(100, (matched / qNorm.length) * 100));
        if (!best || sim > best.similarity) best = { similarity: sim, matchedChars: matched, src: item.src };
      }
      if (best && best.similarity > 0) {
        rows.push({
          paragraphIndex: para.index,
          preview: para.text.slice(0, 80),
          chars: qNorm.length,
          similarity: best.similarity,
          matchedChars: best.matchedChars,
          sourceId: best.src.id,
          sourceTitle: best.src.title,
        });
      }
    }
    rows.sort((a, b) => b.similarity - a.similarity);
    return rows.slice(0, top);
  }

  /* 待查文本 vs 一组来源文档（自建库纵向互查）。 */
  check(queryText, sources, opts = {}) {
    /* 允许传库索引：只在候选集合里逐字比对，大库时快很多 */
    const indexed = opts.index && typeof opts.index.candidates === "function" ? opts.index : null;
    const pool = indexed ? indexed.candidates(queryText) : sources;
    const totalSources = indexed ? pool.length : (sources ? sources.length : 0);
    const maxFragments = opts.maxFragments || MAX_FRAGMENTS;
    const includeFragments = opts.includeFragments !== false;
    const qObj = normalizeForMatch(queryText);
    const qNorm = qObj.norm;
    const total = qNorm.length;
    const result = {
      engine: { algorithm: "char_ngram_fingerprint", k: this.k, minMatchChars: this.minMatchChars },
      similarity: 0,
      matchedChars: 0,
      totalChars: total,
      citationRate: 0,
      fragments: [],
      sources: [],
      note: "",
      prefilter: { used: false, skipped: 0, maxHamming: 0 },
    };
    if (total === 0 || !pool || !pool.length) {
      result.note = "自建库为空或没有可比对文本，本次无库内匹配";
      return result;
    }

    /* 条目多的时候先做 SimHash 粗筛：汉明距离 > 阈值 的直接跳过逐字比对 */
    /* 粗筛是「显式开启」的：当前自建库规模（几百篇内）逐字比对更准，
       等库到几千篇再用它加速（配合分桶索引）。 */
    const usePrefilter = opts.prefilter === true && totalSources >= 30 && total >= 150;
    const qSim = usePrefilter ? simhash64(qNorm, 5) : null;
    const maxHamming = Number(opts.maxHamming) > 0 ? Number(opts.maxHamming) : 20;
    let skipped = 0;
    result.prefilter = { used: usePrefilter, skipped: 0, maxHamming };
    const perSource = [];
    const allIntervals = [];
    for (const src of pool) {
      const sNorm = src.norm != null ? src.norm : normalizeForMatch(src.text || "").norm;
      if (usePrefilter && sNorm.length >= 80) {
        if (hamming64(qSim, simhash64(sNorm, 5)) > maxHamming) { skipped += 1; continue; }
      }
      const runs = this.findRuns(qNorm, sNorm);
      if (!runs.length) continue;
      const matched = coveredLength(runs);
      if (matched <= 0) continue;
      perSource.push({ source: src, runs, matched });
      for (const r of runs) allIntervals.push(r);
    }

    if (!perSource.length) {
      result.prefilter.skipped = skipped;
      result.note = `在 ${totalSources} 篇库内文档中未发现达到阈值的相似片段` +
        (skipped ? `（SimHash 粗筛跳过 ${skipped} 篇明显不同的文档）` : "");
      return result;
    }

    result.prefilter.skipped = skipped;
    const overallMatched = coveredLength(allIntervals);
    result.similarity = round1(Math.min(100, (overallMatched / total) * 100));
    result.matchedChars = overallMatched;

    /* 扣除「正常引用」后的相似度：引号内容 + 带 [n] 的句子不算重复 */
    if (opts.quoteAware !== false) {
      const spans = citationSpans(queryText);
      let exemptNorm = 0;
      for (const [os, oe] of spans) {
        const seg = normalizeForMatch(String(queryText).slice(os, oe));
        exemptNorm += seg.norm.length;
      }
      const exempt = Math.min(exemptNorm, total);
      const effectiveTotal = Math.max(0, total - exempt);
      let citedMatched = 0;
      for (const [s0, e0] of allIntervals) citedMatched += Math.max(0, e0 - s0);
      const effectiveMatched = Math.max(0, overallMatched - Math.min(citedMatched, exempt));
      result.paragraphs = this.alignParagraphs(opts.paragraphs || String(queryText).split(/\n+/), sources, { top: opts.paragraphTop || 10 });
      result.quota = {
        exemptChars: exempt,
        exemptRate: total ? round1((exempt / total) * 100) : 0,
        similarityExcludingQuotes: effectiveTotal ? round1(Math.min(100, (effectiveMatched / effectiveTotal) * 100)) : 0,
      };
    }

    const sourcesSummary = perSource
      .slice()
      .sort((a, b) => b.matched - a.matched)
      .map((item) => {
        const entry = {
          id: item.source.id,
          title: item.source.title,
          sourceType: item.source.sourceType || item.source.source_type || "library",
          similarity: round1(Math.min(100, (item.matched / total) * 100)),
          matchedChars: item.matched,
        };
        if (item.source.url) entry.url = item.source.url;
        if (item.source.extra) entry.extra = item.source.extra;
        return entry;
      });

    const candidates = [];
    for (const item of perSource) {
      for (const [s, e] of item.runs) candidates.push([s, e, item.source]);
    }
    candidates.sort((a, b) => (b[1] - b[0]) - (a[1] - a[0]));
    const selected = [];
    for (const [s, e, src] of candidates) {
      const length = e - s;
      let heavily = false;
      for (const [es, ee] of selected) {
        if (overlap(s, e, es, ee) > 0.6 * Math.min(length, ee - es)) { heavily = true; break; }
      }
      if (!heavily) selected.push([s, e, src]);
      if (selected.length >= maxFragments) break;
    }
    selected.sort((a, b) => a[0] - b[0]);

    const fragments = [];
    if (includeFragments) {
      selected.forEach(([s, e, src], i) => {
        const [oS, oE] = origSpan(qObj, s, e);
        const { excerpt, hStart, hEnd } = makeExcerpt(queryText, oS, oE);
        const frag = {
          id: "frag-" + (i + 1),
          excerpt,
          matchStart: hStart,
          matchEnd: hEnd,
          offset: oS,
          length: Math.max(0, oE - oS),
          matchedChars: e - s,
          sourceId: src.id,
          sourceTitle: src.title,
          sourceType: src.sourceType || src.source_type || "library",
        };
        if (src.url) frag.sourceUrl = src.url;
        if (src.extra) frag.sourceExtra = src.extra;
        fragments.push(frag);
      });
    }

    const fragCount = {};
    for (const f of fragments) fragCount[f.sourceId] = (fragCount[f.sourceId] || 0) + 1;
    for (const entry of sourcesSummary) entry.fragmentCount = fragCount[entry.id] || 0;

    result.fragments = fragments;
    result.sources = sourcesSummary;
    result.citationRate = fragments.length ? estimateCitationRate(fragments) : 0;
    return result;
  }

  againstLibrary(queryText, docs, opts) {
    const out = this.check(queryText, docs, opts);
    out.libraryDocCount = docs ? docs.length : 0;
    if (!docs || !docs.length) out.note = "该自建库暂时为空，上传往届论文或作业后即可参与比对";
    return out;
  }

  /* 横向互查：一批文档两两比对，输出相似文档对与每篇最高相似度。 */
  horizontalCheck(docs, opts = {}) {
    const maxPairs = opts.maxPairs || 200;
    const maxFragsPerPair = opts.maxFragmentsPerPair || 8;
    const normalized = docs.map((d) => [d, normalizeForMatch(d.text || "")]);
    const gramSets = normalized.map(([, o]) => new Set(o.norm.length >= this.k ? gramHashes(o.norm, this.k) : []));
    const pairRecords = [];
    const n = docs.length;
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        if (maxPairs > 0 && pairRecords.length >= maxPairs) break;
        const [docA, objA] = normalized[i];
        const [docB, objB] = normalized[j];
        let simAB, simBA, matched, frags;
        if (objA.norm && objA.norm === objB.norm) {
          simAB = simBA = 100;
          matched = objA.norm.length;
          frags = this._fragmentsForPair(docA, docB, maxFragsPerPair);
        } else {
          const resAB = this._pairOneDirection(docA, docB, objA, gramSets[j], maxFragsPerPair);
          const resBA = this._pairOneDirection(docB, docA, objB, gramSets[i], maxFragsPerPair);
          simAB = resAB.similarity; simBA = resBA.similarity;
          matched = Math.max(resAB.matchedChars, resBA.matchedChars);
          frags = resAB.similarity >= resBA.similarity ? resAB.fragments : resBA.fragments;
        }
        const pairSim = round1(Math.max(simAB, simBA));
        if (pairSim <= 0) continue;
        pairRecords.push({
          docAId: docA.id, docATitle: docA.title,
          docBId: docB.id, docBTitle: docB.title,
          similarity: pairSim, similarityAtoB: simAB, similarityBtoA: simBA,
          matchedChars: matched, fragments: frags.slice(0, maxFragsPerPair),
        });
      }
    }
    pairRecords.sort((a, b) => b.similarity - a.similarity);

    const byDoc = docs.map((d) => {
      const sims = [];
      for (const p of pairRecords) {
        if (p.docAId === d.id) sims.push([p.similarity, p.docBTitle]);
        else if (p.docBId === d.id) sims.push([p.similarity, p.docATitle]);
      }
      if (!sims.length) {
        return { docId: d.id, title: d.title, maxSimilarity: 0, averageSimilarity: 0, topMatchTitle: "", matchedDocs: 0 };
      }
      let maxSim = -1, topTitle = "";
      let sum = 0;
      for (const [s, t] of sims) { if (s > maxSim) { maxSim = s; topTitle = t; } sum += s; }
      return {
        docId: d.id, title: d.title, maxSimilarity: round1(maxSim),
        averageSimilarity: round1(sum / sims.length), topMatchTitle: topTitle, matchedDocs: sims.length,
      };
    });
    byDoc.sort((a, b) => (b.maxSimilarity - a.maxSimilarity) || (b.averageSimilarity - a.averageSimilarity));

    return {
      mode: "horizontal",
      engine: { algorithm: "char_ngram_fingerprint", k: this.k, minMatchChars: this.minMatchChars },
      documentCount: n,
      pairCount: pairRecords.length,
      similarity: pairRecords.length ? pairRecords[0].similarity : 0,
      pairs: pairRecords,
      byDoc,
      note: "横向互查仅在本次批次内存中完成，未入库的文档不会保存原文",
    };
  }

  _pairOneDirection(queryDoc, sourceDoc, queryObj, sourceGramSet, maxFragments) {
    const k = this.k;
    const total = queryObj.norm.length;
    if (total === 0 || !sourceGramSet.size || total < k) {
      return { similarity: 0, matchedChars: 0, fragments: [] };
    }
    const runs = this.findRunsWithSet(queryObj.norm, sourceGramSet);
    if (!runs.length) return { similarity: 0, matchedChars: 0, fragments: [] };
    const matchedChars = coveredLength(runs);
    const similarity = round1(Math.min(100, (matchedChars / total) * 100));
    const fragments = runs.slice(0, maxFragments).map(([s, e], i) => {
      const [oStr, oEnd] = origSpan(queryObj, s, e);
      const { excerpt, hStart, hEnd } = makeExcerpt(queryObj.original, oStr, oEnd);
      return {
        id: "pair-frag-" + (i + 1),
        fromDocId: queryDoc.id, fromDocTitle: queryDoc.title,
        againstDocId: sourceDoc.id, againstDocTitle: sourceDoc.title,
        excerpt, matchStart: hStart, matchEnd: hEnd,
        offset: oStr, length: Math.max(0, oEnd - oStr), matchedChars: e - s,
      };
    });
    return { similarity, matchedChars, fragments };
  }

  _fragmentsForPair(docA, docB, maxFragments) {
    const text = String(docA.text || "");
    const excerpt = text.slice(0, 220).trim();
    if (!excerpt) return [];
    return [{
      id: "pair-frag-1",
      fromDocId: docA.id, fromDocTitle: docA.title,
      againstDocId: docB.id, againstDocTitle: docB.title,
      excerpt, matchStart: 0, matchEnd: excerpt.length,
      offset: 0, length: excerpt.length, matchedChars: excerpt.length,
    }].slice(0, maxFragments);
  }
}

export function band(score) {
  if (score < 35) return { key: "low", label: "低疑似" };
  if (score < 65) return { key: "medium", label: "中疑似" };
  return { key: "high", label: "高疑似" };
}
