"""可解释的本地论文相似度引擎。

算法：字符 n-gram（默认 13 字符）指纹 + 精确命中去重 + 区间合并 + 覆盖率计算。
特点：
- 纯本地、确定性、无第三方依赖，可用于自建库纵向/横向互查；
- 命中片段带原文偏移与摘录，方便前端高亮；
- 不保存整篇原文，只返回命中片段。
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Iterable

from .text import NormalizedText, estimate_citation_rate, make_excerpt, normalize_for_match

DEFAULT_K = 13
DEFAULT_MIN_MATCH_CHARS = 16
MAX_FRAGMENTS = 60


@dataclass
class SourceDocument:
    id: str
    title: str
    text: str
    source_type: str = "library"
    url: str | None = None
    extra: dict = field(default_factory=dict)


def _gram_hash(gram: str) -> int:
    return int.from_bytes(hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest(), "big")


def _gram_hashes(norm: str, k: int) -> list[int]:
    if len(norm) < k:
        return []
    return [_gram_hash(norm[i : i + k]) for i in range(len(norm) - k + 1)]


def _merge_intervals(intervals: Iterable[tuple[int, int]], gap: int = 0) -> list[tuple[int, int]]:
    ordered = sorted(intervals)
    if not ordered:
        return []
    merged: list[tuple[int, int]] = [ordered[0]]
    for start, end in ordered[1:]:
        last_s, last_e = merged[-1]
        if start <= last_e + gap:
            merged[-1] = (last_s, max(last_e, end))
        else:
            merged.append((start, end))
    return merged


def _covered_length(intervals: Iterable[tuple[int, int]]) -> int:
    return sum(max(0, e - s) for s, e in _merge_intervals(intervals))


def _overlap(a_s: int, a_e: int, b_s: int, b_e: int) -> int:
    return max(0, min(a_e, b_e) - max(a_s, b_s))


class SimilarityEngine:
    def __init__(self, k: int = DEFAULT_K, min_match_chars: int = DEFAULT_MIN_MATCH_CHARS):
        self.k = max(6, int(k))
        self.min_match_chars = max(8, int(min_match_chars))

    def _find_runs(self, q_norm: str, source_norm: str) -> list[tuple[int, int]]:
        """返回 query 规范化文本中命中 source 的字符区间（左闭右开）。"""
        k = self.k
        if len(q_norm) < k or len(source_norm) < k:
            return []
        q_hashes = _gram_hashes(q_norm, k)
        s_hashes = set(_gram_hashes(source_norm, k))
        matched = [h in s_hashes for h in q_hashes]
        runs: list[tuple[int, int]] = []
        i = 0
        n = len(matched)
        while i < n:
            if not matched[i]:
                i += 1
                continue
            j = i
            while j < n and matched[j]:
                j += 1
            start = i
            end = j - 1 + k  # 最后一个命中 gram 的结束位置（左闭右开）
            if end - start >= self.min_match_chars:
                runs.append((start, end))
            i = j
        return _merge_intervals(runs, gap=4)

    def check(
        self,
        query_text: str,
        sources: list[SourceDocument],
        *,
        max_fragments: int = MAX_FRAGMENTS,
        include_fragments: bool = True,
    ) -> dict:
        q_norm_obj = normalize_for_match(query_text)
        q_norm = q_norm_obj.norm
        total = len(q_norm)
        base_result = {
            "engine": {
                "algorithm": "char_ngram_fingerprint",
                "k": self.k,
                "minMatchChars": self.min_match_chars,
            },
            "similarity": 0.0,
            "matchedChars": 0,
            "totalChars": total,
            "citationRate": 0.0,
            "fragments": [],
            "sources": [],
            "note": "",
        }
        if total == 0 or not sources:
            base_result["note"] = "自建库为空或没有可比对文本，本次无库内匹配"
            return base_result

        # 每个来源独立找命中区间
        per_source: list[dict] = []
        all_intervals: list[tuple[int, int]] = []
        for src in sources:
            s_norm = normalize_for_match(src.text).norm
            runs = self._find_runs(q_norm, s_norm)
            if not runs:
                continue
            matched = _covered_length(runs)
            if matched <= 0:
                continue
            per_source.append({"source": src, "runs": runs, "matched": matched})
            all_intervals.extend(runs)

        if not per_source:
            base_result["note"] = f"在 {len(sources)} 篇库内文档中未发现达到阈值的相似片段"
            return base_result

        overall_matched = _covered_length(all_intervals)
        similarity = round(min(100.0, overall_matched / total * 100.0), 1)

        # 按来源汇总
        sources_summary = []
        for item in sorted(per_source, key=lambda x: x["matched"], reverse=True):
            src: SourceDocument = item["source"]
            sim = round(min(100.0, item["matched"] / total * 100.0), 1)
            entry = {
                "id": src.id,
                "title": src.title,
                "sourceType": src.source_type,
                "similarity": sim,
                "matchedChars": item["matched"],
            }
            if src.url:
                entry["url"] = src.url
            if src.extra:
                entry["extra"] = src.extra
            sources_summary.append(entry)

        # 生成去重后的片段：优先保留匹配更长的片段，抑制大面积重叠
        candidates: list[tuple[int, int, SourceDocument]] = []
        for item in per_source:
            for s, e in item["runs"]:
                candidates.append((s, e, item["source"]))
        candidates.sort(key=lambda x: (x[1] - x[0]), reverse=True)
        selected: list[tuple[int, int, SourceDocument]] = []
        for s, e, src in candidates:
            length = e - s
            heavily_overlapped = False
            for es, ee, _ in selected:
                if _overlap(s, e, es, ee) > 0.6 * min(length, ee - es):
                    heavily_overlapped = True
                    break
            if not heavily_overlapped:
                selected.append((s, e, src))
            if len(selected) >= max_fragments:
                break
        selected.sort(key=lambda x: x[0])

        fragments: list[dict] = []
        if include_fragments:
            for idx, (s, e, src) in enumerate(selected, start=1):
                orig_start, orig_end = q_norm_obj.orig_span(s, e)
                excerpt, h_start, h_end = make_excerpt(query_text, orig_start, orig_end)
                frag = {
                    "id": f"frag-{idx}",
                    "excerpt": excerpt,
                    "matchStart": h_start,
                    "matchEnd": h_end,
                    "offset": orig_start,
                    "length": max(0, orig_end - orig_start),
                    "matchedChars": e - s,
                    "sourceId": src.id,
                    "sourceTitle": src.title,
                    "sourceType": src.source_type,
                }
                if src.url:
                    frag["sourceUrl"] = src.url
                if src.extra:
                    frag["sourceExtra"] = src.extra
                fragments.append(frag)

        # 每个来源的片段计数
        frag_count: dict[str, int] = {}
        for f in fragments:
            frag_count[f["sourceId"]] = frag_count.get(f["sourceId"], 0) + 1
        for entry in sources_summary:
            entry["fragmentCount"] = frag_count.get(entry["id"], 0)

        citation_rate = estimate_citation_rate(fragments) if fragments else 0.0
        base_result.update(
            {
                "similarity": similarity,
                "matchedChars": overall_matched,
                "citationRate": citation_rate,
                "fragments": fragments,
                "sources": sources_summary,
                "note": "",
            }
        )
        return base_result

    def against_library(self, query_text: str, docs: list[SourceDocument]) -> dict:
        """纵向查重：待查文本与库内文档比对。"""
        result = self.check(query_text, docs)
        result["libraryDocCount"] = len(docs)
        if not docs:
            result["note"] = "该自建库暂时为空，上传往届论文或作业后即可参与比对"
        return result

    def horizontal_check(
        self,
        docs: list[dict],
        *,
        max_pairs: int = 200,
        max_fragments_per_pair: int = 8,
    ) -> dict:
        """横向互查：同一批次文档两两比对。

        docs: [{"id": str, "title": str, "text": str}, ...]
        返回 pair 列表、每篇文档的最大/平均相似度及高亮片段。
        """
        normalized = [(d, normalize_for_match(d["text"])) for d in docs]
        pair_records: list[dict] = []
        # 预计算每个文档的 gram hash 集合以加速两两比对
        gram_sets = []
        for _, obj in normalized:
            if len(obj.norm) >= self.k:
                gram_sets.append(set(_gram_hashes(obj.norm, self.k)))
            else:
                gram_sets.append(set())

        n = len(docs)
        for i in range(n):
            for j in range(i + 1, n):
                if 0 < max_pairs <= len(pair_records):
                    break
                doc_a, obj_a = normalized[i]
                doc_b, obj_b = normalized[j]
                if obj_a.norm == obj_b.norm and obj_a.norm:
                    # 完全相同的文档：双向 100%，片段取整篇开头摘录
                    sim_ab = sim_ba = 100.0
                    matched = len(obj_a.norm)
                    fwd_frags = self._fragments_for_pair(doc_a, doc_b, obj_a, obj_b, max_fragments_per_pair)
                    rev_frags = fwd_frags
                else:
                    res_ab = self._pair_one_direction(doc_a, doc_b, obj_a, gram_sets[j], max_fragments_per_pair)
                    res_ba = self._pair_one_direction(doc_b, doc_a, obj_b, gram_sets[i], max_fragments_per_pair)
                    sim_ab = res_ab["similarity"]
                    sim_ba = res_ba["similarity"]
                    matched = max(res_ab["matchedChars"], res_ba["matchedChars"])
                    fwd_frags = res_ab["fragments"] if res_ab["similarity"] >= res_ba["similarity"] else res_ba["fragments"]
                    rev_frags = []
                pair_sim = round(max(sim_ab, sim_ba), 1)
                if pair_sim <= 0:
                    continue
                pair_records.append(
                    {
                        "docAId": doc_a["id"],
                        "docATitle": doc_a["title"],
                        "docBId": doc_b["id"],
                        "docBTitle": doc_b["title"],
                        "similarity": pair_sim,
                        "similarityAtoB": sim_ab,
                        "similarityBtoA": sim_ba,
                        "matchedChars": matched,
                        "fragments": (fwd_frags or rev_frags)[:max_fragments_per_pair],
                    }
                )

        pair_records.sort(key=lambda p: p["similarity"], reverse=True)

        by_doc: list[dict] = []
        for d in docs:
            sims = []
            for p in pair_records:
                if p["docAId"] == d["id"]:
                    sims.append((p["similarity"], p["docBTitle"]))
                elif p["docBId"] == d["id"]:
                    sims.append((p["similarity"], p["docATitle"]))
            if sims:
                max_sim, top_title = max(sims, key=lambda x: x[0])
                avg = round(sum(s for s, _ in sims) / len(sims), 1)
                by_doc.append(
                    {
                        "docId": d["id"],
                        "title": d["title"],
                        "maxSimilarity": round(max_sim, 1),
                        "averageSimilarity": avg,
                        "topMatchTitle": top_title,
                        "matchedDocs": len(sims),
                    }
                )
            else:
                by_doc.append(
                    {
                        "docId": d["id"],
                        "title": d["title"],
                        "maxSimilarity": 0.0,
                        "averageSimilarity": 0.0,
                        "topMatchTitle": "",
                        "matchedDocs": 0,
                    }
                )
        by_doc.sort(key=lambda x: (x["maxSimilarity"], x["averageSimilarity"]), reverse=True)

        return {
            "mode": "horizontal",
            "engine": {
                "algorithm": "char_ngram_fingerprint",
                "k": self.k,
                "minMatchChars": self.min_match_chars,
            },
            "documentCount": n,
            "pairCount": len(pair_records),
            "similarity": pair_records[0]["similarity"] if pair_records else 0.0,
            "pairs": pair_records,
            "byDoc": by_doc,
            "note": "横向互查仅在本次批次内存中完成，未入库的文档不会保存原文",
        }

    def _pair_one_direction(
        self,
        query_doc: dict,
        source_doc: dict,
        query_obj: NormalizedText,
        source_gram_set: set[int],
        max_fragments: int,
    ) -> dict:
        k = self.k
        total = len(query_obj.norm)
        if total == 0 or not source_gram_set or total < k:
            return {"similarity": 0.0, "matchedChars": 0, "fragments": []}
        q_hashes = _gram_hashes(query_obj.norm, k)
        matched = [h in source_gram_set for h in q_hashes]
        runs: list[tuple[int, int]] = []
        i = 0
        while i < len(matched):
            if not matched[i]:
                i += 1
                continue
            j = i
            while j < len(matched) and matched[j]:
                j += 1
            end = j - 1 + k
            if end - i >= self.min_match_chars:
                runs.append((i, end))
            i = j
        runs = _merge_intervals(runs, gap=4)
        if not runs:
            return {"similarity": 0.0, "matchedChars": 0, "fragments": []}
        matched_chars = _covered_length(runs)
        similarity = round(min(100.0, matched_chars / total * 100.0), 1)
        fragments = []
        for idx, (s, e) in enumerate(runs[:max_fragments], start=1):
            orig_s, orig_e = query_obj.orig_span(s, e)
            excerpt, h_s, h_e = make_excerpt(query_obj.original, orig_s, orig_e)
            fragments.append(
                {
                    "id": f"pair-frag-{idx}",
                    "fromDocId": query_doc["id"],
                    "fromDocTitle": query_doc["title"],
                    "againstDocId": source_doc["id"],
                    "againstDocTitle": source_doc["title"],
                    "excerpt": excerpt,
                    "matchStart": h_s,
                    "matchEnd": h_e,
                    "offset": orig_s,
                    "length": max(0, orig_e - orig_s),
                    "matchedChars": e - s,
                }
            )
        return {"similarity": similarity, "matchedChars": matched_chars, "fragments": fragments}

    def _fragments_for_pair(
        self,
        doc_a: dict,
        doc_b: dict,
        obj_a: NormalizedText,
        obj_b: NormalizedText,
        max_fragments: int,
    ) -> list[dict]:
        text = doc_a["text"]
        end = min(len(text), 220)
        excerpt = text[:end].strip()
        if not excerpt:
            return []
        return [
            {
                "id": "pair-frag-1",
                "fromDocId": doc_a["id"],
                "fromDocTitle": doc_a["title"],
                "againstDocId": doc_b["id"],
                "againstDocTitle": doc_b["title"],
                "excerpt": excerpt,
                "matchStart": 0,
                "matchEnd": len(excerpt),
                "offset": 0,
                "length": len(excerpt),
                "matchedChars": min(len(obj_a.norm), len(obj_b.norm)),
            }
        ][:max_fragments]