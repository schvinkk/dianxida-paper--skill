"""参考文献工坊：GB/T 7714 常见格式规范化、类型推断、重复与缺项检查。

纯本地确定性规则，不调用外部服务、不保存原文。可处理粘贴的文献列表，也可从
上传的论文（.docx / .pdf / .txt / .md）中定位“参考文献”章节并抽取条目。
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from .preflight import (
    _detect_sections, _docx_headings, _markdown_headings, _reference_entries,
)
from .text import DocumentParseError, parse_document

ENGINE_VERSION = "references-1.0"
_TYPE_RE = re.compile(r"\[(J|M|D|C|N|R|S|P|A|G|Z|DB|EB|CP)(/OL)?\]")
_YEAR_RE = re.compile(r"(?:19|20)\d{2}")
_DOI_RE = re.compile(r"10\.\d{4,9}/[^\s,，;；]+", re.I)
_URL_RE = re.compile(r"(?:https?://|www\.)[^\s，。；;]+", re.I)
_NUM_PREFIX_RE = re.compile(r"^\s*\[(\d{1,4})\]\s*(.+)$")
_NUM_DOT_RE = re.compile(r"^\s*(\d{1,4})\s*[.、．]\s*(.+)$")
_GB_AUTHOR_SPLIT = re.compile(r"\.\s+|．\s*")

_TYPE_LABELS = {
    "J": "期刊文章", "M": "图书/专著", "D": "学位论文", "C": "会议论文", "N": "报纸文章",
    "R": "报告", "S": "标准", "P": "专利", "A": "析出文献", "G": "汇编", "Z": "其他",
    "DB": "数据库", "EB": "电子资源", "CP": "计算机程序",
}


def _infer_type(text: str) -> tuple[str, bool]:
    """返回 (type_code, has_online_flag)。"""
    t = (text or "").lower()
    if _URL_RE.search(t) or "doi.org" in t:
        return "EB", True
    if any(k in t for k in ("学位论文", "硕士论文", "博士论文", "dissertation", "thesis")):
        return "D", False
    if any(k in t for k in ("学报", "期刊", "杂志", "journal", "review")):
        return "J", False
    if any(k in t for k in ("大学", "学院", "研究院", "研究所", "学位", "university", "institute")):
        return "D", False
    if any(k in t for k in ("会议", "conference", "proceedings", "symposium", "workshop")):
        return "C", False
    if any(k in t for k in ("专利", "patent")):
        return "P", False
    if any(k in t for k in ("报纸", "日报", "晚报", "newspaper")):
        return "N", False
    if any(k in t for k in ("报告", "report")):
        return "R", False
    if any(k in t for k in ("出版社", "press", "出版", "book", "专著")) and "学报" not in t and "期刊" not in t:
        return "M", False
    if any(k in t for k in ("research", "studies", "科学", "经济", "管理", "技术")):
        return "J", False
    return "J", False


def _clean_authors(authors: str) -> str:
    a = re.sub(r"\s+", " ", authors or "").strip(" .．,，;；")
    a = re.sub(r"\s*[,，]\s*", ", ", a)
    return a.strip(" ,，;；")


def _split_authors_title(prefix: str) -> tuple[str, str]:
    """在“作者. 题名”中定位分隔点；兼容英文作者缩写中的句点。"""
    text = re.sub(r"\s+", " ", prefix or "").strip(" .．。")
    if not text:
        return "", ""
    candidates: list[tuple[int, int]] = []
    for m in re.finditer(r"\.\s+|．\s*", text):
        left = text[:m.start()].strip(" ,，;；")
        right = text[m.end():].strip()
        if not left or not right or len(left) > 90:
            continue
        if right.startswith((",", "，", ";", "；", ".", "．", "&", "and ")):
            continue
        candidates.append((m.start(), m.end()))
    if candidates:
        a0, b0 = candidates[0]
        authors = text[:a0].strip()
        title = text[b0:].strip()
        if authors and title:
            return _clean_authors(authors), title.strip(" .．。")
    return "", text.strip(" .．。")


def _split_title_source_without_marker(rest: str) -> tuple[str, str]:
    """没有类型标识时，借助出版年份把“题名. 刊名, 2021...”拆开。"""
    text = (rest or "").strip(" .．。")
    ym = _YEAR_RE.search(text)
    if not ym:
        return text, ""
    left = text[:ym.start()].rstrip(" ,，.．。")
    seps = list(re.finditer(r"\.\s+|．|。\s*", left))
    if seps:
        s = seps[-1]
        title = left[:s.start()].strip(" .．。")
        source = left[s.end():].strip(" ,，.．。:：")
        tail = f"{source}, {text[ym.start():]}".strip(" ,，")
        if title and source:
            return title, tail
    return left.strip(" .．。"), text[ym.start():].strip()


def _extract_tail_meta(tail: str) -> dict[str, str]:
    year = ""
    ym = _YEAR_RE.search(tail or "")
    if ym:
        year = ym.group(0)
    source = ""
    if tail:
        source = re.split(r"[,，]?\s*(?:19|20)\d{2}", tail, maxsplit=1)[0]
        source = source.strip(" ,，.．。:：")
    volume = issue = pages = ""
    rest = tail[ym.end():] if ym else tail
    rest = (rest or "").strip(" ,，.．")
    m = re.match(r"^(\d{1,4})?\s*[（(](\d{1,4})[)）]\s*(?:[:：]\s*([0-9A-Za-z\-–—]+))?", rest)
    if m:
        volume = m.group(1) or ""
        issue = m.group(2) or ""
        pages = m.group(3) or ""
    else:
        m2 = re.match(r"^(\d{1,4})?\s*[:：]\s*([0-9A-Za-z\-–—]+)", rest)
        if m2:
            volume = m2.group(1) or ""
            pages = m2.group(2) or ""
        else:
            m3 = re.search(r"[:：]\s*([0-9A-Za-z\-–—]+)", rest)
            if m3:
                pages = m3.group(1)
    return {"source": source, "year": year, "volume": volume, "issue": issue, "pages": pages}


def _normalize_tail(tail: str) -> str:
    t = re.sub(r"\s+", " ", tail or "").strip(" ,，.．。")
    t = t.replace("，", ", ").replace("（", "(").replace("）", ")")
    t = re.sub(r"\s*[,，]\s*", ", ", t)
    t = re.sub(r"\s*[:：]\s*(?=[0-9\u4e00-\u9fff])", ": ", t)
    t = re.sub(r"\s+", " ", t)
    t = t.rstrip(" .．。")
    return t


def _normalize_entry(raw: str, idx: int) -> dict[str, Any]:
    text = re.sub(r"\s+", " ", raw or "").strip()
    issues: list[dict[str, Any]] = []
    tm = _TYPE_RE.search(text)
    if tm:
        explicit_type = tm.group(1).upper()
        online = bool(tm.group(2))
        marker = f"[{explicit_type}{'/OL' if online else ''}]"
        type_code = explicit_type
        type_inferred = False
        pre = text[:tm.start()].strip(" .．,，")
        tail = text[tm.end():].strip(" .．,，")
    else:
        explicit_type = ""
        online = False
        type_code, online = _infer_type(text)
        marker = f"[{type_code}{'/OL' if online else ''}]"
        type_inferred = True
        pre = text
        tail = ""

    authors, title = "", ""
    if type_inferred:
        # 没有 [J] 等标识时，先拆作者，再从剩余部分拆题名与出处
        a, rest = _split_authors_title(pre)
        if a and rest and " " in rest[:40] or a:
            authors = a
        if a and rest:
            url_m0 = _URL_RE.search(rest)
            if url_m0:
                title = rest[:url_m0.start()].strip(" .．。,，")
                tail = rest[url_m0.start():].strip(" .．。,，")
            else:
                title, parsed_tail = _split_title_source_without_marker(rest)
                tail = parsed_tail if parsed_tail else ""
        else:
            title, tail = _split_title_source_without_marker(pre)
    else:
        authors, title = _split_authors_title(pre)
        if not authors:
            # 没有句点分隔时，把类型标识前的内容整体视作题名
            title = pre.strip(" .．。")
        elif not title:
            title = ""

    title = re.sub(r"\s+", " ", title or "").strip(" .．。,，;；")
    tail = (tail or "").strip(" .．,，;；")
    meta = _extract_tail_meta(tail)
    year = meta.get("year") or ""
    if not year:
        ym = _YEAR_RE.search(text)
        if ym:
            year = ym.group(0)
    source = meta.get("source") or ""
    doi_m = _DOI_RE.search(text)
    url_m = _URL_RE.search(text)
    doi = doi_m.group(0).rstrip(".,;；，。") if doi_m else ""
    url = url_m.group(0).rstrip(".,;；，。") if url_m else ""

    if len(text) < 12:
        issues.append({"severity": "high", "code": "too_short", "message": "条目过短，无法判断作者、题名与出处。"})
    if not authors:
        issues.append({"severity": "medium", "code": "missing_author", "message": "未识别到作者，请检查是否缺少“作者.”或分隔符写成了全角符号。"})
    if not title:
        issues.append({"severity": "medium", "code": "missing_title", "message": "未识别到题名，请检查作者与题名之间是否用“. ”分隔。"})
    if type_inferred:
        issues.append({
            "severity": "low", "code": "type_inferred",
            "message": f"缺少文献类型标识，已根据内容推测补为 {marker}（{_TYPE_LABELS.get(type_code, '文献')}），请人工核对。",
        })
    if not year:
        issues.append({"severity": "medium", "code": "missing_year", "message": "未识别到出版年份，请补充 4 位年份。"})
    if not source and not url and not doi:
        issues.append({"severity": "medium", "code": "missing_source", "message": "未识别到刊名、出版社、学位授予单位或网址/DOI 等出处信息。"})

    if authors and title:
        normalized = f"{authors}. {title}{marker}."
        tail_norm = _normalize_tail(tail)
        if not tail_norm and year:
            tail_norm = year
        if tail_norm:
            normalized += f" {tail_norm}."
        normalized = re.sub(r"\.{2,}", ".", normalized).strip()
    else:
        normalized = re.sub(r"\s+", " ", text)
        normalized = re.sub(r"\[(?:J|M|D|C|N|R|S|P|A|G|Z|DB|EB|CP)(?:/OL)?\]", "", normalized).strip()
        normalized = normalized.replace("（", "(").replace("）", ")")
        if marker and not normalized.endswith(marker):
            normalized = f"{normalized} {marker}".strip()

    return {
        "index": idx,
        "authors": authors,
        "title": title,
        "typeCode": type_code,
        "typeLabel": _TYPE_LABELS.get(type_code, "文献"),
        "typeMarker": marker,
        "typeInferred": type_inferred,
        "year": year,
        "source": source,
        "volume": meta.get("volume") or "",
        "issue": meta.get("issue") or "",
        "pages": meta.get("pages") or "",
        "doi": doi,
        "url": url,
        "raw": raw,
        "normalized": normalized,
        "issues": issues,
    }


def _split_entries(text: str) -> list[tuple[int | None, str]]:
    raw_text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    # 支持整段粘贴（多个 [n] 连在一行）
    chunks: list[str] = []
    for line in raw_text.split("\n"):
        line = line.strip()
        if not line:
            continue
        if len(re.findall(r"\[\d{1,4}\]", line)) >= 2:
            chunks.extend(x.strip() for x in re.split(r"(?=\[\d{1,4}\]\s*)", line) if x.strip())
        else:
            chunks.append(line)
    out: list[tuple[int | None, str]] = []
    for chunk in chunks:
        t = re.sub(r"\s+", " ", chunk).strip()
        if not t or len(t) < 6:
            continue
        if re.fullmatch(r"(?:参考文献|主要参考文献|references?|bibliography)[:：]?", t, re.I):
            continue
        t = re.sub(r"^[•·▪\-–—*]\s*", "", t)
        num: int | None = None
        m = _NUM_PREFIX_RE.match(t)
        if m:
            num = int(m.group(1))
            t = m.group(2).strip()
        else:
            m = _NUM_DOT_RE.match(t)
            if m:
                num = int(m.group(1))
                t = m.group(2).strip()
        out.append((num, t[:1200]))
    return out


def _signature(entry: dict[str, Any]) -> str:
    base = (entry.get("title") or entry.get("raw") or "")
    base = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "", base).lower()
    if entry.get("year"):
        base += "|" + str(entry["year"])
    return base


def analyze_references(text: str) -> dict[str, Any]:
    """解析文献列表文本并输出规范化结果、问题与 GB/T 7714 常见形式。"""
    source_text = str(text or "").strip()
    parsed = _split_entries(source_text)
    entries: list[dict[str, Any]] = []
    original_numbers: list[int | None] = []
    for number, raw in parsed:
        entry = _normalize_entry(raw, len(entries) + 1)
        entry["originalNumber"] = number
        entries.append(entry)
        original_numbers.append(number)

    # 重复检查：题名+年份签名相同，或 DOI 相同
    sig_seen: dict[str, int] = {}
    doi_seen: dict[str, int] = {}
    duplicates: list[dict[str, Any]] = []
    for e in entries:
        sig = _signature(e)
        hit = None
        if len(sig) >= 10 and sig in sig_seen:
            hit = sig_seen[sig]
        if e.get("doi"):
            dk = e["doi"].lower()
            if dk in doi_seen and doi_seen[dk] != e["index"]:
                hit = doi_seen[dk]
            else:
                doi_seen[dk] = e["index"]
        if hit is not None:
            e["duplicateOf"] = hit
            e["issues"].append({"severity": "medium", "code": "duplicate", "message": f"与第 {hit} 条文献疑似重复，建议核对后合并。"})
            duplicates.append({"index": e["index"], "duplicateOf": hit, "preview": e["normalized"][:120]})
        else:
            if len(sig) >= 10:
                sig_seen[sig] = e["index"]

    # 编号检查
    numbered = [n for n in original_numbers if n is not None]
    numbering_issues: list[dict[str, Any]] = []
    if numbered and len(numbered) < len(entries):
        numbering_issues.append({"severity": "low", "code": "numbering_mixed", "message": "部分条目带编号、部分没有编号；整理结果已统一按出现顺序重新编号。"})
    if len(numbered) >= 2:
        dup_nums = sorted(n for n, c in Counter(numbered).items() if c > 1)
        if dup_nums:
            numbering_issues.append({"severity": "medium", "code": "numbering_duplicate", "message": "原文出现重复编号：" + "、".join(f"[{n}]" for n in dup_nums[:10]) + "。整理结果已重新编号。"})
        gaps = sorted(set(range(min(numbered), max(numbered) + 1)) - set(numbered))
        if gaps:
            numbering_issues.append({"severity": "low", "code": "numbering_gap", "message": "原文编号不连续，缺少：" + "、".join(f"[{n}]" for n in gaps[:10]) + "。整理结果已重新编号。"})
        if sorted(numbered) != list(range(1, len(numbered) + 1)) and not dup_nums and not gaps:
            numbering_issues.append({"severity": "low", "code": "numbering_start", "message": "原文编号不是从 [1] 开始的连续编号，整理结果已从 [1] 重新编号。"})

    formatted_lines: list[str] = []
    for i, e in enumerate(entries, start=1):
        e["number"] = i
        formatted_lines.append(f"[{i}] {e['normalized']}")
    formatted_text = "\n".join(formatted_lines)

    issues: list[dict[str, Any]] = list(numbering_issues)
    if duplicates:
        issues.append({"severity": "medium", "code": "duplicate_references", "message": f"发现 {len(duplicates)} 条疑似重复文献，请合并后重新编号。", "sample": duplicates[0]["preview"]})
    if not entries and source_text:
        issues.append({"severity": "high", "code": "no_entries", "message": "没有识别到有效的参考文献条目。请每行粘贴一条文献，或上传含“参考文献”章节的论文。"})

    type_inferred = sum(1 for e in entries if e["typeInferred"])
    missing_year = sum(1 for e in entries if not e["year"])
    missing_author = sum(1 for e in entries if not e["authors"])
    missing_title = sum(1 for e in entries if not e["title"])
    missing_source = sum(1 for e in entries if not e["source"] and not e["url"] and not e["doi"])
    issue_count = sum(len(e["issues"]) for e in entries) + len(issues)

    stats = {
        "total": len(entries),
        "normalizedCount": len(entries),
        "typeInferredCount": type_inferred,
        "missingYearCount": missing_year,
        "missingAuthorCount": missing_author,
        "missingTitleCount": missing_title,
        "missingSourceCount": missing_source,
        "duplicateCount": len(duplicates),
        "issueCount": issue_count,
        "autoFixedCount": sum(
            1 for e in entries
            if re.sub(r"\s+", "", str(e.get("normalized") or "")) != re.sub(r"\s+", "", str(e.get("raw") or ""))
        ),
    }
    report = {
        "engineVersion": ENGINE_VERSION,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "stats": stats,
        "entries": entries,
        "duplicates": duplicates,
        "numberingIssues": numbering_issues,
        "issues": issues,
        "formattedText": formatted_text,
        "disclaimer": "参考文献工坊按 GB/T 7714 常见规则做确定性整理与提示，文献类型推断、作者/刊名拆分仍需结合学校规范和原始文献人工核对；不替代数据库检索或文献真实性核验。",
    }
    report["markdown"] = render_references_markdown(report)
    return report


def extract_references_from_document(data: bytes, filename: str, *, max_bytes: int | None = None) -> str:
    """从上传的论文/文献文件中抽取参考文献原文（仅内存）。"""
    kwargs: dict[str, Any] = {}
    if max_bytes is not None:
        kwargs["max_bytes"] = max_bytes
    parsed = parse_document(data, filename, **kwargs)
    ext = (filename.rsplit(".", 1)[-1] if "." in (filename or "") else "").lower()
    headings: list[dict[str, Any]] = []
    if ext == "docx":
        headings = _docx_headings(data)
    elif ext in {"md", "markdown"}:
        headings = _markdown_headings(parsed.text)
    paragraphs = [re.sub(r"\s+", " ", p).strip() for p in parsed.paragraphs if p and p.strip()]
    _expected, detected = _detect_sections(paragraphs, headings)
    ref_hit = detected.get("references")
    if ref_hit:
        entries, _end = _reference_entries(paragraphs, int(ref_hit["index"]))
        lines: list[str] = []
        for e in entries:
            if e.get("number") is not None:
                lines.append(f"[{e['number']}] {e['text']}")
            else:
                lines.append(str(e.get("text") or ""))
        if lines:
            return "\n".join(lines)
    # 没有找到“参考文献”章节时，把整份文档视为文献列表
    return "\n".join(paragraphs)


def render_references_markdown(report: dict[str, Any]) -> str:
    s = report.get("stats") or {}
    lines = [
        "# PaperForge 参考文献规范化结果",
        "",
        f"- 共识别 {s.get('total', 0)} 条参考文献",
        f"- 自动补全类型标识 {s.get('typeInferredCount', 0)} 条 · 缺少年份 {s.get('missingYearCount', 0)} 条 · 疑似重复 {s.get('duplicateCount', 0)} 条",
        f"- 生成时间：{report.get('generatedAt', '—')} · 引擎：{report.get('engineVersion', '—')}",
        "",
        "## 一、规范化后的参考文献（GB/T 7714 常见形式）",
        "",
        "```text",
        report.get("formattedText", ""),
        "```",
        "",
        "## 二、原文问题汇总",
        "",
    ]
    issues = report.get("issues") or []
    if not issues:
        lines.append("- 未发现编号或重复问题。")
    for it in issues:
        lines.append(f"- [{it.get('severity')}] {it.get('message')}" + (f"（示例：{it.get('sample')}）" if it.get("sample") else ""))
    lines += ["", "## 三、逐条提示", ""]
    for e in report.get("entries") or []:
        flags = [i["message"] for i in e.get("issues", [])]
        if flags:
            lines.append(f"- 第 {e['index']} 条：{'；'.join(flags)}")
        else:
            lines.append(f"- 第 {e['index']} 条：格式完整，未发现明显缺项。")
    lines += ["", "---", "", f"> {report.get('disclaimer', '')}", ""]
    return "\n".join(lines)
