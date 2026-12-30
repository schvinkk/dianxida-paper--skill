"""公开学术源补充检测：OpenAlex / Crossref / Semantic Scholar。

诚实声明：公开学术源通常只检索题录与摘要，覆盖率有限，不能替代 PaperPass 等全库查重。
网络失败时此模块返回可解释的降级状态，不阻断其他检测链路。
"""
from __future__ import annotations

import html
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

import httpx

from .similarity import SimilarityEngine, SourceDocument
from .text import split_paragraphs

OPENALEX_URL = "https://api.openalex.org/works"
CROSSREF_URL = "https://api.crossref.org/works"
S2_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
USER_AGENT = "PaperForge/1.0 (academic-prescreen; mailto:paperforge@example.invalid)"


class AcademicProviderError(RuntimeError):
    pass


@dataclass
class AcademicRecord:
    provider: str
    title: str
    abstract: str = ""
    url: str | None = None
    doi: str | None = None
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    venue: str | None = None

    @property
    def match_text(self) -> str:
        parts = [self.title, self.abstract]
        return "\n".join(p for p in parts if p)


_CACHE: dict[tuple, tuple[float, list[AcademicRecord]]] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_TTL = 3600.0
_CACHE_MAX = 128


def _cache_get(key: tuple) -> list[AcademicRecord] | None:
    now = time.monotonic()
    with _CACHE_LOCK:
        item = _CACHE.get(key)
        if item and now - item[0] < _CACHE_TTL:
            return item[1]
        if item:
            _CACHE.pop(key, None)
    return None


def _cache_set(key: tuple, records: list[AcademicRecord]) -> None:
    with _CACHE_LOCK:
        if len(_CACHE) >= _CACHE_MAX:
            oldest = min(_CACHE, key=lambda k: _CACHE[k][0])
            _CACHE.pop(oldest, None)
        _CACHE[key] = (time.monotonic(), records)


def clear_academic_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def _clean_abstract(value: str | None) -> str:
    if not value:
        return ""
    txt = re.sub(r"<[^>]+>", " ", value)
    txt = html.unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()


def _openalex_abstract(inverted: dict[str, list[int]] | None) -> str:
    if not inverted or not isinstance(inverted, dict):
        return ""
    positions: list[tuple[int, str]] = []
    for word, idxs in inverted.items():
        if isinstance(idxs, list):
            for pos in idxs:
                if isinstance(pos, int):
                    positions.append((pos, word))
    if not positions:
        return ""
    max_pos = max(pos for pos, _ in positions)
    words = [""] * (max_pos + 1)
    for pos, word in sorted(positions):
        if 0 <= pos <= max_pos:
            words[pos] = word
    return re.sub(r"\s+", " ", " ".join(w for w in words if w)).strip()


def _extract_search_query(text: str, title_hint: str = "") -> str:
    parts: list[str] = []
    if title_hint:
        parts.append(title_hint.strip())
    paragraphs = split_paragraphs(text)
    body = ""
    for p in paragraphs:
        if len(p) >= 30 and not re.match(r"^(关键词|key\s*words|目\s*录|参考文献)", p, re.I):
            body = p
            break
    if body:
        # 取首句/前 140 字作为检索词，避免把整篇论文作为 query
        first = re.split(r"[。！？.!?\n]", body, maxsplit=1)[0]
        parts.append((first or body)[:140])
    query = " ".join(parts).strip()
    if not query:
        query = (paragraphs[0] if paragraphs else text)[:140]
    return query[:220]


class AcademicSourcesClient:
    """三个公开学术 API 的容错客户端，可注入 httpx.Client 便于离线测试。"""

    def __init__(
        self,
        *,
        timeout: float = 8.0,
        mailto: str | None = None,
        limit_per_source: int = 6,
        transport: httpx.BaseTransport | None = None,
        max_workers: int = 3,
        engine: SimilarityEngine | None = None,
    ):
        self.timeout = timeout
        self.mailto = mailto if mailto is not None else os.getenv("PAPERFORGE_ACADEMIC_MAILTO", "")
        self.limit = max(1, min(10, int(limit_per_source)))
        self.max_workers = max(1, min(6, int(max_workers)))
        self.engine = engine or SimilarityEngine()
        self._client = httpx.Client(
            timeout=httpx.Timeout(timeout, connect=min(timeout, 5.0)),
            follow_redirects=True,
            transport=transport,
            headers={"User-Agent": USER_AGENT + (f" mailto:{self.mailto}" if self.mailto else "")},
        )

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass

    def _get_json(self, url: str, params: dict) -> dict:
        try:
            resp = self._client.get(url, params=params)
        except httpx.TimeoutException as exc:
            raise AcademicProviderError("连接超时") from exc
        except httpx.HTTPError as exc:
            raise AcademicProviderError("网络不可用") from exc
        if resp.status_code == 429:
            raise AcademicProviderError("触发公开接口限流，请稍后重试")
        if resp.status_code >= 400:
            raise AcademicProviderError(f"上游返回 HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise AcademicProviderError("上游返回格式异常") from exc
        if not isinstance(data, dict):
            raise AcademicProviderError("上游返回格式异常")
        return data

    def search_openalex(self, query: str) -> list[AcademicRecord]:
        params: dict[str, Any] = {"search": query, "per-page": self.limit}
        if self.mailto:
            params["mailto"] = self.mailto
        data = self._get_json(OPENALEX_URL, params)
        records: list[AcademicRecord] = []
        for item in data.get("results") or []:
            if not isinstance(item, dict):
                continue
            title = item.get("display_name") or item.get("title") or ""
            if not title:
                continue
            abstract = _openalex_abstract(item.get("abstract_inverted_index"))
            authors: list[str] = []
            for a in item.get("authorships") or []:
                if isinstance(a, dict):
                    author = a.get("author") or {}
                    name = author.get("display_name") if isinstance(author, dict) else None
                    if name:
                        authors.append(name)
            loc = item.get("primary_location") or {}
            url = item.get("doi") or (loc.get("landing_page_url") if isinstance(loc, dict) else None) or item.get("id")
            records.append(
                AcademicRecord(
                    provider="openalex",
                    title=str(title).strip(),
                    abstract=abstract,
                    url=url if isinstance(url, str) else None,
                    doi=item.get("doi") if isinstance(item.get("doi"), str) else None,
                    authors=authors[:6],
                    year=item.get("publication_year") if isinstance(item.get("publication_year"), int) else None,
                    venue=((loc.get("source") or {}).get("display_name") if isinstance(loc, dict) and isinstance(loc.get("source"), dict) else None),
                )
            )
        return records

    def search_crossref(self, query: str) -> list[AcademicRecord]:
        params: dict[str, Any] = {
            "query.bibliographic": query,
            "rows": self.limit,
            "select": "DOI,title,abstract,author,issued,container-title,URL",
        }
        if self.mailto:
            params["mailto"] = self.mailto
        data = self._get_json(CROSSREF_URL, params)
        message = data.get("message") or {}
        records: list[AcademicRecord] = []
        for item in message.get("items") or []:
            if not isinstance(item, dict):
                continue
            titles = item.get("title") or []
            title = titles[0] if isinstance(titles, list) and titles else (titles if isinstance(titles, str) else "")
            if not title:
                continue
            authors = []
            for a in item.get("author") or []:
                if isinstance(a, dict):
                    name = " ".join(x for x in [a.get("given"), a.get("family")] if x)
                    if name:
                        authors.append(name)
            year = None
            issued = item.get("issued") or {}
            if isinstance(issued, dict):
                dp = issued.get("date-parts") or []
                if isinstance(dp, list) and dp and isinstance(dp[0], list) and dp[0]:
                    val = dp[0][0]
                    if isinstance(val, int):
                        year = val
            containers = item.get("container-title") or []
            venue = containers[0] if isinstance(containers, list) and containers else None
            doi = item.get("DOI")
            records.append(
                AcademicRecord(
                    provider="crossref",
                    title=re.sub(r"\s+", " ", str(title)).strip(),
                    abstract=_clean_abstract(item.get("abstract")),
                    url=item.get("URL") or (f"https://doi.org/{doi}" if doi else None),
                    doi=doi if isinstance(doi, str) else None,
                    authors=authors[:6],
                    year=year,
                    venue=venue if isinstance(venue, str) else None,
                )
            )
        return records

    def search_semantic_scholar(self, query: str) -> list[AcademicRecord]:
        params = {
            "query": query,
            "limit": self.limit,
            "fields": "title,abstract,year,authors,url,venue,externalIds",
        }
        data = self._get_json(S2_URL, params)
        records: list[AcademicRecord] = []
        for item in data.get("data") or []:
            if not isinstance(item, dict):
                continue
            title = item.get("title") or ""
            if not title:
                continue
            authors = []
            for a in item.get("authors") or []:
                if isinstance(a, dict) and a.get("name"):
                    authors.append(str(a["name"]))
            ext = item.get("externalIds") or {}
            doi = ext.get("DOI") if isinstance(ext, dict) else None
            records.append(
                AcademicRecord(
                    provider="semantic_scholar",
                    title=re.sub(r"\s+", " ", str(title)).strip(),
                    abstract=_clean_abstract(item.get("abstract")),
                    url=item.get("url") or (f"https://doi.org/{doi}" if doi else None),
                    doi=doi if isinstance(doi, str) else None,
                    authors=authors[:6],
                    year=item.get("year") if isinstance(item.get("year"), int) else None,
                    venue=item.get("venue") if isinstance(item.get("venue"), str) else None,
                )
            )
        return records

    def _run_provider(self, provider: str, query: str) -> tuple[list[AcademicRecord], dict]:
        cache_key = (provider, query, self.limit)
        cached = _cache_get(cache_key)
        if cached is not None:
            return cached, {"status": "ok", "count": len(cached), "cached": True, "error": None}
        fn: Callable[[str], list[AcademicRecord]] = {
            "openalex": self.search_openalex,
            "crossref": self.search_crossref,
            "semantic_scholar": self.search_semantic_scholar,
        }[provider]
        try:
            records = fn(query)
            _cache_set(cache_key, records)
            return records, {"status": "ok" if records else "empty", "count": len(records), "error": None}
        except AcademicProviderError as exc:
            return [], {"status": "failed", "count": 0, "error": str(exc)}
        except Exception:
            return [], {"status": "failed", "count": 0, "error": "公开学术源暂时不可用"}

    def combined_check(
        self,
        text: str,
        *,
        title_hint: str = "",
        providers: tuple[str, ...] = ("openalex", "crossref", "semantic_scholar"),
        max_fragments: int = 40,
    ) -> dict:
        query = _extract_search_query(text, title_hint)
        provider_statuses: dict[str, dict] = {}
        all_records: list[AcademicRecord] = []
        with ThreadPoolExecutor(max_workers=min(self.max_workers, max(1, len(providers)))) as pool:
            futures = {p: pool.submit(self._run_provider, p, query) for p in providers}
            for p in providers:
                try:
                    records, status = futures[p].result()
                except Exception:
                    records, status = [], {"status": "failed", "count": 0, "error": "公开学术源暂时不可用"}
                provider_statuses[p] = status
                all_records.extend(records)

        # 去重（优先 DOI，其次标题）
        seen: set[str] = set()
        deduped: list[AcademicRecord] = []
        for rec in all_records:
            key = (rec.doi or "").lower() if rec.doi else re.sub(r"\s+", "", rec.title).lower()
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            deduped.append(rec)

        sources: list[SourceDocument] = []
        for idx, rec in enumerate(deduped, start=1):
            sources.append(
                SourceDocument(
                    id=f"academic-{idx}",
                    title=rec.title,
                    text=rec.match_text,
                    source_type="academic",
                    url=rec.url,
                    extra={
                        "provider": rec.provider,
                        "authors": rec.authors,
                        "year": rec.year,
                        "venue": rec.venue,
                        "doi": rec.doi,
                    },
                )
            )

        ok_count = sum(1 for s in provider_statuses.values() if s.get("status") in ("ok", "empty"))
        note = "公开学术源仅比对题录与摘要，覆盖范围有限，不替代 PaperPass 等全库检测"
        if deduped:
            result = self.engine.check(text, sources, max_fragments=max_fragments)
            status = "ok" if ok_count == len(providers) else "partial"
        else:
            result = self.engine.check(text, [])
            result["note"] = "公开学术源未返回可比对记录"
            if ok_count == 0:
                status = "failed"
                note = "公开学术源暂时不可用，本次未能完成公开源预检"
            else:
                status = "ok"
                note = "公开学术源未返回可比对记录"
        for src in result.get("sources", []):
            src["sourceType"] = "academic"
        for frag in result.get("fragments", []):
            frag["sourceType"] = "academic"
        result.update(
            {
                "status": status,
                "query": query,
                "recordCount": len(deduped),
                "providerStatuses": provider_statuses,
                "note": note,
                "disclaimer": "公开学术源补充预检不等于官方查重结论",
            }
        )
        if status == "failed":
            result["error"] = "公开学术源暂时不可用，已自动跳过或按规则退款"
        return result

    def combined_check_with_records(
        self, text: str, records: list[AcademicRecord], *, title_hint: str = ""
    ) -> dict:
        """便于测试/离线：直接用给定记录对比。"""
        sources = [
            SourceDocument(
                id=f"academic-{idx}",
                title=rec.title,
                text=rec.match_text,
                source_type="academic",
                url=rec.url,
                extra={
                    "provider": rec.provider,
                    "authors": rec.authors,
                    "year": rec.year,
                    "venue": rec.venue,
                    "doi": rec.doi,
                },
            )
            for idx, rec in enumerate(records, start=1)
        ]
        result = self.engine.check(text, sources)
        result.update(
            {
                "status": "ok" if records else "empty",
                "query": _extract_search_query(text, title_hint),
                "recordCount": len(records),
                "providerStatuses": {},
                "note": "公开学术源仅比对题录与摘要，覆盖范围有限",
                "disclaimer": "公开学术源补充预检不等于官方查重结论",
            }
        )
        return result