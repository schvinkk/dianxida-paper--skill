"""论文体检（免费结构与规范预检）。

只做本地确定性文本分析：章节结构、引用与参考文献一致性、行文长度、占位符与重复段落。
不调用任何外部服务，不保存原文，也不替代学校审查或正式查重 / AIGC 检测。
"""
from __future__ import annotations

import io
import math
import re
import statistics
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable

from .text import DocumentParseError, ParsedDocument, mask_filename, parse_document, split_paragraphs

ENGINE_VERSION = "preflight-2.0"

# (key, 中文名, 别名, 是否必需, 缺失建议)
@dataclass(frozen=True)
class _SectionSpec:
    key: str
    label: str
    aliases: tuple[str, ...]
    required: bool
    hint: str


_SECTIONS: tuple[_SectionSpec, ...] = (
    _SectionSpec("abstract", "摘要", ("摘要", "中文摘要", "abstract"), True, "用 200–400 字交代研究背景、方法、主要发现与结论，避免只写研究计划。"),
    _SectionSpec("keywords", "关键词", ("关键词", "关键字", "keywords", "keywords:"), True, "给出 3–5 个能概括研究对象、方法和主题的关键词，用分号或逗号分隔。"),
    _SectionSpec("intro", "绪论 / 引言", ("绪论", "引言", "前言", "导论", "introduction"), True, "说明研究背景、问题意识、研究意义与本文要解决的问题。"),
    _SectionSpec("literature_review", "文献综述", ("文献综述", "文献回顾", "研究综述", "国内外研究现状", "研究现状", "文献评述", "literature review", "related work"), False, "按主题梳理已有研究，指出分歧与不足，并引出本文的切入点。"),
    _SectionSpec("methods", "研究方法", ("研究方法", "研究设计", "研究内容与方法", "研究方法与数据", "数据与方法", "资料与方法", "材料与方法", "研究框架", "research design", "methodology", "methods"), True, "写清研究对象、数据来源、样本选择、分析方法和局限。"),
    _SectionSpec("results", "结果与分析", ("结果与分析", "结果分析", "研究结果", "实证分析", "实验结果", "数据分析", "案例分析", "调查结果", "结果", "results", "findings"), True, "用图表和文字呈现核心结果，避免只堆数据不作解释。"),
    _SectionSpec("discussion", "讨论", ("讨论", "结果讨论", "结果与讨论", "分析与讨论", "讨论与启示", "discussion"), False, "把结果放回文献脉络中解释，说明理论贡献、实践意义与边界。"),
    _SectionSpec("conclusion", "结论", ("结论", "结语", "研究结论", "结论与展望", "总结与展望", "结论与建议", "结论与政策建议", "结论与启示", "总结", "conclusion", "conclusions"), True, "回答研究问题，概括主要结论、不足与后续研究方向。"),
    _SectionSpec("references", "参考文献", ("参考文献", "主要参考文献", "references", "bibliography"), True, "补齐参考文献表，并核对正文引用与文献条目一一对应。"),
    _SectionSpec("acknowledgment", "致谢", ("致谢", "致谢词", "acknowledgements", "acknowledgments", "acknowledgement", "acknowledgment"), False, "可简要感谢导师、同学与家人的帮助（按学校要求决定是否保留）。"),
)

_SECTION_HINTS = {s.key: s for s in _SECTIONS}
_REFERENCES_KEYS = {"references"}
_AFTER_REFERENCES_RE = re.compile(r"^(致\s*谢|附\s*录|攻读.*期间.*成果|作者简介|acknowledg|appendix|author\s+contribut)", re.I)
_TYPE_MARKER_RE = re.compile(r"\[(?:J|M|D|C|N|R|S|P|A|G|Z|DB|EB|CP)(?:/OL)?\]")
_YEAR_RE = re.compile(r"(?:19|20)\d{2}")
_NUMBERED_REF_RE = re.compile(r"^\s*\[(\d{1,4})\]\s*(.*)$")
_NUMERIC_REF_RE = re.compile(r"^\s*(\d{1,4})[.、．]\s+(.*)$")
_CITATION_NUM_RE = re.compile(r"\[(\d{1,3}(?:\s*[-–—~,，]\s*\d{1,3})*)\]")
_AUTHOR_YEAR_RE = re.compile(
    r"[（(]\s*([\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z\s.,，、&]{0,28})[，,]\s*((?:19|20)\d{2})[a-z]?\s*[)）]"
)
_PLACEHOLDER_RE = re.compile(
    r"(此处(?:填写|展开|补充|添加|完善|插入)|待补充|待完善|TODO|TBD|Lorem\s+ipsum|（\s*略\s*）|\(\s*略\s*\)|(?:^|\s)XXX(?:$|\s)|请在此处)",
    re.I,
)
_EMPTY_BRACKET_RE = re.compile(r"【\s*】|\[\s*\]|（\s*）")
_ACTION_TITLES = {
    "references_missing": "补齐「参考文献」章节",
    "in_text_citations_missing": "在正文补充引用标注",
    "cited_but_missing": "补齐正文引用对应的文献条目",
    "reference_not_cited": "核对未在正文引用的文献",
    "missing_type_marker": "补齐参考文献类型标识",
    "missing_year": "补齐参考文献出版年份",
    "long_paragraphs": "拆分过长段落",
    "long_sentences": "拆分过长句子",
    "long_sentence_ratio": "精简过长句子",
    "few_headings": "完善章节标题层级",
    "abstract_short": "补足摘要内容",
    "abstract_long": "精简摘要篇幅",
    "keywords_count": "调整关键词数量",
    "english_abstract_missing": "核对是否需要英文摘要",
    "section_order": "调整章节顺序",
    "mixed_citation_style": "统一引用标注体例",
    "duplicate_references": "合并重复参考文献",
    "reference_number_gap": "检查参考文献编号连续性",
    "citation_order": "按首次引用顺序调整编号",
    "colloquial_expressions": "减少口语化表达",
    "template_expressions": "减少空泛套话",
    "absolute_expressions": "核对绝对化表述",
    "duplicate_captions": "合并重复的图表编号",
    "caption_missing": "补全图表标题或核对编号",
    "caption_never_referenced": "在正文引用已有图表",
    "caption_number_gap": "检查图表编号连续性",
}
_STYLE_PATTERNS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("colloquial", "口语化表达", "colloquial_expressions", (
        r"我觉得", r"说白了", r"反正", r"搞定", r"挺好的", r"超级(?:好|棒|厉害|多)", r"啥", r"咋",
        r"一大堆", r"乱七八糟", r"说实话", r"大家都知道",
    )),
    ("template", "空泛套话", "template_expressions", (
        r"综上所述", r"总而言之", r"众所周知", r"不难发现", r"显而易见", r"毋庸置疑", r"毫无疑问",
    )),
    ("absolute", "绝对化表述", "absolute_expressions", (
        r"绝对(?:不会|正确|不是|能)", r"必然(?:会|是)", r"一定能", r"一定会", r"百分之百",
        r"首次提出", r"填补(?:了)?(?:该领域|国内|研究)?空白", r"国内外首次", r"前所未有",
    )),
)


_NUMBERING_PREFIX_RE = re.compile(
    r"^(?:第[一二三四五六七八九十百零〇\d]+[章节篇部部分]|"
    r"[一二三四五六七八九十]+[、.]|"
    r"[（(][一二三四五六七八九十\d]+[）)]|"
    r"\d+(?:[.．]\d+){0,3}[、.．\s]?)\s*"
)


def _strip_heading_prefix(text: str) -> str:
    t = re.sub(r"[\s\u3000]+", " ", str(text or "")).strip()
    return _NUMBERING_PREFIX_RE.sub("", t).strip(" :：.．、-—")


def _norm_heading(text: str) -> str:
    t = _strip_heading_prefix(text)
    return re.sub(r"[\s\u3000:：.．、（）()\-—]+", "", t).lower()


def _style_level(style_name: str) -> int | None:
    s = (style_name or "").strip().lower()
    if not s:
        return None
    m = re.search(r"(?:heading|标题)\s*(\d)", s)
    if m:
        return max(1, min(int(m.group(1)), 6))
    if "section" in s or "章标题" in s or "节标题" in s:
        return 1 if "节" not in s else 2
    return None


def _docx_headings(data: bytes) -> list[dict[str, Any]]:
    """从 .docx 段落样式中读取标题层级；解析失败时返回空列表（不影响正文分析）。"""
    if not data or not zipfile.is_zipfile(io.BytesIO(data)):
        return []
    try:
        from docx import Document  # 延迟导入，避免纯文本环境额外开销

        doc = Document(io.BytesIO(data))
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    for p in doc.paragraphs:
        title = re.sub(r"\s+", " ", p.text or "").strip()
        if not title or len(title) > 120:
            continue
        style = p.style.name if p.style is not None else ""
        level = _style_level(style)
        if level:
            out.append({"level": min(max(level, 1), 4), "title": title, "source": "style"})
    return out[:120]


def _markdown_headings(text: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for line in text.splitlines():
        m = re.match(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if m:
            out.append({"level": len(m.group(1)), "title": m.group(2).strip()[:120], "source": "markdown"})
    return out[:120]


def _detect_headings(paragraphs: Iterable[str]) -> list[dict[str, Any]]:
    """无样式文档的启发式标题识别：编号章节、短标题行、常见章节名。"""
    out: list[dict[str, Any]] = []
    for p in paragraphs:
        t = re.sub(r"\s+", " ", str(p or "")).strip()
        if not t or len(t) > 46:
            continue
        if t[-1] in "。；;！!？?，,":
            continue
        level = None
        m = re.match(r"^第[一二三四五六七八九十百零〇\d]+[章篇部]", t)
        if m:
            level = 1
        elif re.match(r"^第[一二三四五六七八九十百零〇\d]+节", t):
            level = 2
        elif re.match(r"^[一二三四五六七八九十]+、", t):
            level = 1
        elif re.match(r"^[（(][一二三四五六七八九十\d]+[）)]", t):
            level = 2
        elif re.match(r"^\d+(?:[.．]\d+){1,3}[、.．\s]+[^\d]", t):
            level = min(t.split()[0].count(".") + 1, 4)
        else:
            if _match_section_specs(t, heading_like=True):
                level = 1
        if level:
            out.append({"level": level, "title": t, "source": "heuristic"})
    return out[:120]


def _match_section_specs(raw: str, *, heading_like: bool = False) -> list[tuple[_SectionSpec, str]]:
    """把一行文本匹配到章节类型；返回 (spec, inline_text)。

    支持三类匹配，解决真实论文标题写法多样导致的漏检：
    1. 去掉编号后与别名完全一致；
    2. 以别名开头并带冒号（兼容“摘要：……”“关键词：……”这种行内写法）；
    3. 短标题中包含足够长的别名（如“实证结果与分析”包含“结果与分析”、
       “Empirical Results”包含“results”）；长句不参与，避免误伤正文。
    """
    p = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not p or len(p) > 600:
        return []
    norm = _norm_heading(p)
    if not norm:
        return []
    sentence_like = p.endswith(("。", "；", ";", "！", "!", "？", "?")) or len(p) > 90
    out: list[tuple[_SectionSpec, str]] = []
    for spec in _SECTIONS:
        for alias in spec.aliases:
            a = _norm_heading(alias)
            if not a:
                continue
            inline = ""
            matched = False
            if norm == a:
                matched = True
            elif p.lower().startswith(alias.lower()):
                tail = p[len(alias):].strip()
                if not tail or tail[0] in ":：.．、 ":
                    matched = True
                    inline = tail.lstrip(":：.．、 ").strip()[:2000]
            if not matched and heading_like and len(a) >= 4 and len(norm) <= 40 and not sentence_like and a in norm:
                matched = True
            if matched:
                out.append((spec, inline))
                break
    return out


def _section_candidates(paragraphs: list[str]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for idx, raw in enumerate(paragraphs):
        p = re.sub(r"\s+", " ", raw or "").strip()
        if not p:
            continue
        heading_like = len(p) <= 46 and not p.endswith(("。", "；", ";", "！", "!", "？", "?"))
        for spec, inline in _match_section_specs(p, heading_like=heading_like):
            if spec.key in found:
                continue
            found[spec.key] = {"index": idx, "heading": p[:80], "inline": inline}
    return found


def _detect_sections(paragraphs: list[str], headings: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    found = _section_candidates(paragraphs)
    # 标题样式也能确认章节存在（去掉编号后匹配）
    heading_candidates = [h["title"] for h in headings]
    for h in heading_candidates:
        for spec, _inline in _match_section_specs(h, heading_like=True):
            if spec.key in found:
                continue
            # 在正文段落中定位同一标题，找不到则记录标题文本
            idx = next((i for i, p in enumerate(paragraphs) if _strip_heading_prefix(p) == _strip_heading_prefix(h)), 0)
            found[spec.key] = {"index": idx, "heading": h[:80], "inline": ""}
    expected = []
    for spec in _SECTIONS:
        hit = found.get(spec.key)
        expected.append({
            "key": spec.key,
            "label": spec.label,
            "required": spec.required,
            "found": bool(hit),
            "heading": hit["heading"] if hit else "",
        })
    return expected, found


def _section_word_count(paragraphs: list[str], start: int, stop_indexes: set[int]) -> int:
    total = 0
    for i in range(start + 1, len(paragraphs)):
        if i in stop_indexes:
            break
        total += len(re.sub(r"\s", "", paragraphs[i]))
        if total > 20000:
            break
    return total


def _build_outline(paragraphs: list[str], headings: list[dict[str, Any]], detected: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if headings:
        heading_idx: list[int] = []
        used: set[int] = set()
        for h in headings:
            title = h["title"]
            idx = next((i for i, p in enumerate(paragraphs) if i not in used and (p == title or _strip_heading_prefix(p) == _strip_heading_prefix(title))), None)
            if idx is not None:
                used.add(idx)
                heading_idx.append(idx)
                items.append({"level": min(int(h.get("level") or 1), 4), "title": title[:90], "wordCount": 0, "index": idx})
    if not items:
        for key, hit in sorted(detected.items(), key=lambda kv: kv[1]["index"]):
            items.append({"level": 1, "title": hit["heading"][:90], "wordCount": 0, "index": hit["index"]})
    # 估算每节字数
    idxs = sorted({int(it["index"]) for it in items})
    for it in items:
        cur = int(it["index"])
        nxt = next((x for x in idxs if x > cur), len(paragraphs))
        chars = sum(len(re.sub(r"\s", "", paragraphs[i])) for i in range(cur + 1, nxt))
        it["wordCount"] = chars
    return [{"level": it["level"], "title": it["title"], "wordCount": it["wordCount"]} for it in items[:30]]


def _reference_entries(paragraphs: list[str], ref_index: int | None) -> tuple[list[dict[str, Any]], int | None]:
    if ref_index is None:
        return [], None
    end = len(paragraphs)
    for i in range(ref_index + 1, len(paragraphs)):
        p = paragraphs[i].strip()
        if not p:
            continue
        if _AFTER_REFERENCES_RE.match(p) and len(p) <= 50:
            end = i
            break
        if i > ref_index + 1 and re.match(r"^第[一二三四五六七八九十\d]+[章节篇]", p) and len(p) <= 50:
            end = i
            break
    body = "\n".join(paragraphs[ref_index + 1:end])
    entries: list[dict[str, Any]] = []
    chunks = re.split(r"(?m)(?=^\s*\[\d{1,4}\]\s*)", body)
    numbered = any(_NUMBERED_REF_RE.match(c.strip()) for c in chunks if c.strip())
    if not numbered:
        chunks = re.split(r"(?m)(?=^\s*\d{1,4}[.、．]\s+)", body)
    for chunk in chunks:
        for line in str(chunk or "").splitlines():
            t = re.sub(r"\s+", " ", line).strip()
            if len(t) < 12:
                continue
            m = _NUMBERED_REF_RE.match(t)
            num = int(m.group(1)) if m else None
            text = (m.group(2) if m else t).strip()
            if not m:
                m2 = _NUMERIC_REF_RE.match(t)
                if m2:
                    num = int(m2.group(1))
                    text = m2.group(2).strip()
            if len(text) >= 10:
                entries.append({"number": num, "text": text[:400]})
    # 没有编号且合并成一整段时按句号/换行粗略切分
    if not entries and body.strip():
        for p in paragraphs[ref_index + 1:end]:
            t = p.strip()
            if len(t) >= 12:
                entries.append({"number": None, "text": t[:400]})
    # 去重编号重复项
    seen_nums: set[int] = set()
    clean: list[dict[str, Any]] = []
    for e in entries:
        if e["number"] is not None:
            if e["number"] in seen_nums:
                continue
            seen_nums.add(e["number"])
        clean.append(e)
    return clean[:500], end


def _expand_citation_spec(spec: str) -> list[int]:
    nums: list[int] = []
    for part in re.split(r"[,，]", spec):
        part = part.strip()
        m = re.match(r"^(\d{1,3})\s*[-–—~]\s*(\d{1,3})$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a <= b and b - a <= 100:
                nums.extend(range(a, b + 1))
            else:
                nums.extend([a, b])
        elif part.isdigit():
            nums.append(int(part))
    return nums


def _citation_preview(text: str, limit: int = 120) -> str:
    t = re.sub(r"\s+", " ", text or "").strip()
    return t if len(t) <= limit else t[:limit - 1] + "…"


def _ref_signature(text: str) -> str:
    t = _TYPE_MARKER_RE.sub("", text or "")
    t = re.sub(r"\[[^\]]*\]", "", t)
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "", t).lower()


def _analyze_citations(paragraphs: list[str], text: str, ref_index: int | None) -> dict[str, Any]:
    entries, ref_end = _reference_entries(paragraphs, ref_index)
    ref_numbers = sorted({e["number"] for e in entries if e["number"] is not None})
    if ref_index is not None:
        if ref_end is not None:
            before = "\n".join(paragraphs[:ref_index])
            after = "\n".join(paragraphs[ref_end:])
            body_text = before + "\n" + after
        else:
            body_text = "\n".join(paragraphs[:ref_index])
    else:
        body_text = text

    cited: set[int] = set()
    numbered_markers = 0
    first_appearance: list[int] = []
    for m in _CITATION_NUM_RE.finditer(body_text):
        # 排除年份区间或孤立括号：仅接受 1-4 位数字与常见引用分隔
        nums = _expand_citation_spec(m.group(1))
        if not nums:
            continue
        # [2020] 这类单个四位数不作为编号引用
        if len(nums) == 1 and nums[0] >= 1000:
            continue
        for n in nums:
            if n not in cited:
                first_appearance.append(n)
            cited.add(n)
        numbered_markers += 1
    author_year_markers = len(_AUTHOR_YEAR_RE.findall(body_text))

    missing_numbers = sorted(cited - set(ref_numbers)) if ref_numbers else sorted(cited) if entries else []
    unused_numbers: list[int] = []
    # 只要正文使用了编号引用，就应核对文献表中未被引用的编号；即使同时出现
    # “（作者，年份）”的叙述性引用，也不能放过整条未被引用的文献。
    if ref_numbers and numbered_markers:
        unused_numbers = sorted(set(ref_numbers) - cited)

    # 重复文献：标题/作者/出处整体签名相同，或 DOI 相同。
    duplicate_pairs: list[dict[str, Any]] = []
    sig_seen: dict[str, int] = {}
    doi_seen: dict[str, int] = {}
    doi_re = re.compile(r"10\.\d{4,9}/[^\s,，;；]+", re.I)
    for idx, e in enumerate(entries):
        sig = _ref_signature(e["text"])
        if len(sig) >= 12:
            if sig in sig_seen:
                duplicate_pairs.append({"first": sig_seen[sig], "duplicate": idx + 1, "sample": _citation_preview(e["text"], 100)})
            else:
                sig_seen[sig] = idx + 1
        for doi in doi_re.findall(e["text"]):
            key = doi.lower().rstrip(".,;；，。")
            if len(key) < 8:
                continue
            if key in doi_seen and doi_seen[key] != idx + 1:
                if not any(p["duplicate"] == idx + 1 for p in duplicate_pairs):
                    duplicate_pairs.append({"first": doi_seen[key], "duplicate": idx + 1, "sample": _citation_preview(e["text"], 100)})
            else:
                doi_seen[key] = idx + 1

    number_gaps: list[int] = []
    if len(ref_numbers) >= 2:
        number_gaps = sorted(set(range(min(ref_numbers), max(ref_numbers) + 1)) - set(ref_numbers))
    citation_order_ok = first_appearance == sorted(first_appearance) if len(first_appearance) >= 2 else True

    marker_status = []
    year_status = []
    for e in entries:
        marker_status.append(bool(_TYPE_MARKER_RE.search(e["text"])))
        year_status.append(bool(_YEAR_RE.search(e["text"])))
    total = len(entries)
    with_marker = sum(marker_status)
    with_year = sum(year_status)

    issues: list[dict[str, Any]] = []
    if total == 0 and (numbered_markers or author_year_markers):
        issues.append({"severity": "high", "code": "references_missing", "message": "正文出现了引用标注，但没有找到「参考文献」章节或文献条目。"})
    if total > 0 and numbered_markers == 0 and author_year_markers == 0:
        issues.append({"severity": "high", "code": "in_text_citations_missing", "message": "已列出参考文献，但正文未发现 [n] 或（作者，年份）格式的引用标注。"})
    if missing_numbers:
        sample = "、".join(f"[{n}]" for n in missing_numbers[:8])
        issues.append({"severity": "high", "code": "cited_but_missing", "message": f"正文引用了 {len(missing_numbers)} 个编号，但参考文献表中没有对应条目：{sample}。"})
    if unused_numbers:
        sample = "、".join(f"[{n}]" for n in unused_numbers[:8])
        first_unused = next((e for e in entries if e.get("number") in unused_numbers), None)
        issues.append({
            "severity": "medium", "code": "reference_not_cited",
            "message": f"有 {len(unused_numbers)} 条参考文献未在正文中引用：{sample}。请核对是否为多余条目或漏标引用。",
            "sample": _citation_preview(first_unused["text"], 110) if first_unused else "",
        })
    if duplicate_pairs:
        dup_nums = "、".join(f"第 {p['duplicate']} 条" for p in duplicate_pairs[:6])
        issues.append({
            "severity": "medium", "code": "duplicate_references",
            "message": f"发现 {len(duplicate_pairs)} 条疑似重复的参考文献（{dup_nums}），请合并为一条并同步正文编号。",
            "sample": duplicate_pairs[0].get("sample", ""),
        })
    if number_gaps:
        gaps_sample = "、".join(f"[{n}]" for n in number_gaps[:8])
        issues.append({"severity": "low", "code": "reference_number_gap", "message": f"参考文献编号不连续，缺少：{gaps_sample}。请检查是否误删条目导致跳号。"})
    if not citation_order_ok:
        order_sample = "→".join(f"[{n}]" for n in first_appearance[:10])
        issues.append({
            "severity": "low", "code": "citation_order",
            "message": "正文编号首次出现的顺序与文献表顺序不一致。若学校采用 GB/T 7714 顺序编码制，应按正文首次引用顺序重新编号。",
            "sample": order_sample,
        })
    if numbered_markers > 0 and author_year_markers > 0:
        issues.append({
            "severity": "low", "code": "mixed_citation_style",
            "message": f"同时检测到编号引用（{numbered_markers} 处）与作者-年份引用（{author_year_markers} 处）。除学校明确允许混用外，建议按体例统一为一种格式。",
        })
    missing_marker = [e for e, ok in zip(entries, marker_status) if not ok]
    if missing_marker:
        issues.append({
            "severity": "medium", "code": "missing_type_marker",
            "message": f"有 {len(missing_marker)} 条参考文献缺少 [J]/[M]/[D]/[EB/OL] 等文献类型标识（GB/T 7714 常见要求）。",
            "sample": _citation_preview(missing_marker[0]["text"]),
        })
    missing_year = [e for e, ok in zip(entries, year_status) if not ok]
    if missing_year:
        issues.append({
            "severity": "low", "code": "missing_year",
            "message": f"有 {len(missing_year)} 条参考文献未识别到出版年份。",
            "sample": _citation_preview(missing_year[0]["text"]),
        })

    points = 0.0
    if total > 0:
        points += 8.0
    if numbered_markers or author_year_markers:
        points += 7.0
    if total > 0:
        completeness = (with_marker + with_year) / (2 * total)
        points += 6.0 * completeness
    if missing_numbers:
        points -= min(6.0, 3.0 * len(missing_numbers))
    if unused_numbers and len(unused_numbers) / max(total, 1) > 0.4:
        points -= 2.0
    if total > 0 and numbered_markers == 0 and author_year_markers == 0:
        points -= 4.0
    if duplicate_pairs:
        points -= min(3.0, 1.5 * len(duplicate_pairs))
    if number_gaps:
        points -= 1.0
    if not citation_order_ok:
        points -= 1.0
    if numbered_markers > 0 and author_year_markers > 0:
        points -= 1.0
    score = max(0.0, min(25.0, points))
    unused_previews = [
        {"number": e.get("number"), "text": _citation_preview(e["text"], 140)}
        for e in entries if e.get("number") in unused_numbers
    ][:8]
    return {
        "score": round(score, 1),
        "max": 25,
        "referenceCount": total,
        "numberedReferenceCount": len(ref_numbers),
        "inTextCitationCount": numbered_markers + author_year_markers,
        "numberedCitationCount": numbered_markers,
        "authorYearCitationCount": author_year_markers,
        "citedNumbers": sorted(cited)[:120],
        "missingReferences": missing_numbers[:60],
        "unusedReferences": unused_numbers[:60],
        "unusedPreviews": unused_previews,
        "duplicateReferenceCount": len(duplicate_pairs),
        "duplicateReferences": duplicate_pairs[:10],
        "referenceNumberGaps": number_gaps[:20],
        "firstAppearanceOrder": first_appearance[:40],
        "withTypeMarker": with_marker,
        "withYear": with_year,
        "issues": issues,
        "entriesPreview": [_citation_preview(e["text"], 160) for e in entries[:8]],
        "note": "基于编号引用、作者-年份引用与 GB/T 7714 常见格式规则的启发式检查，需人工复核。",
    }


def _section_text(paragraphs: list[str], hit: dict[str, Any] | None, boundaries: set[int]) -> str:
    if not hit:
        return ""
    parts: list[str] = []
    inline = re.sub(r"\s+", " ", str(hit.get("inline") or "")).strip()
    if inline:
        parts.append(inline)
    start = int(hit.get("index", 0))
    for i in range(start + 1, len(paragraphs)):
        if i in boundaries:
            break
        parts.append(paragraphs[i])
    return "\n".join(parts).strip()


def _analyze_structure_quality(
    paragraphs: list[str],
    expected: list[dict[str, Any]],
    detected: dict[str, dict[str, Any]],
    heading_list: list[dict[str, Any]],
) -> dict[str, Any]:
    """摘要字数、关键词数量、中英文摘要配套、章节顺序等结构质量检查。"""
    # 任何章节标题（包括未纳入 detected 的第二个摘要标题）都应作为分段边界
    boundaries: set[int] = set()
    for i, p in enumerate(paragraphs):
        if len(p) <= 46 and _match_section_specs(p, heading_like=True):
            boundaries.add(i)
    for h in heading_list:
        title = str(h.get("title") or "")
        for i, p in enumerate(paragraphs):
            if p == title or _strip_heading_prefix(p) == _strip_heading_prefix(title):
                boundaries.add(i)
                break

    issues: list[dict[str, Any]] = []
    abstract = {"found": False, "chars": 0, "words": 0, "isEnglish": False, "englishPresent": False}
    keywords = {"found": False, "count": 0, "items": []}

    hit_abs = detected.get("abstract")
    if hit_abs:
        text_abs = _section_text(paragraphs, hit_abs, boundaries)
        text_abs = re.sub(r"^(?:中文|英文)?(?:摘\s*要|abstract)\s*[:：]?\s*", "", text_abs, flags=re.I).strip()
        chars = len(re.sub(r"\s", "", text_abs))
        ascii_chars = sum(1 for c in text_abs if ord(c) < 128)
        is_english = bool(text_abs) and ascii_chars / max(1, len(text_abs)) > 0.55
        words = len(re.findall(r"[A-Za-z]+(?:[-'][A-Za-z]+)*", text_abs))
        english_heading = any(
            re.sub(r"[\s:：]+", "", p).lower() in {"abstract", "englishabstract", "英文摘要"}
            for p in paragraphs if len(p) <= 40
        )
        english_present = bool(is_english or english_heading)
        abstract = {"found": True, "chars": chars, "words": words, "isEnglish": is_english, "englishPresent": english_present}
        if chars == 0:
            issues.append({"severity": "medium", "code": "abstract_short", "message": "识别到「摘要」标题，但没有读取到摘要正文，请补全后再提交。"})
        elif is_english:
            if words and words < 80:
                issues.append({"severity": "medium", "code": "abstract_short", "message": f"英文摘要约 {words} 词，篇幅偏短（常见要求 80–150 词，以学校规范为准）。"})
            elif words > 400:
                issues.append({"severity": "low", "code": "abstract_long", "message": f"英文摘要约 {words} 词，篇幅偏长，建议精简到核心研究问题、方法与结论。"})
        else:
            if chars < 120:
                issues.append({"severity": "medium", "code": "abstract_short", "message": f"摘要约 {chars} 字，篇幅偏短（常见要求 200–400 字）。请确认已交代研究背景、方法、主要发现与结论。"})
            elif chars > 800:
                issues.append({"severity": "low", "code": "abstract_long", "message": f"摘要约 {chars} 字，篇幅偏长，建议精简到 200–400 字，突出研究问题、方法与结论。"})
        if not is_english and not english_present and chars > 0:
            issues.append({"severity": "low", "code": "english_abstract_missing", "message": "未识别到英文摘要（Abstract）。多数高校本科/硕士学位论文要求中英文摘要配套，请按学校规范核对。"})

    hit_kw = detected.get("keywords")
    if hit_kw:
        text_kw = _section_text(paragraphs, hit_kw, boundaries)
        text_kw = re.sub(r"^(?:关\s*键\s*词|关键字|key\s*words?)\s*[:：]?\s*", "", text_kw, flags=re.I)
        first_line = next((ln.strip() for ln in text_kw.splitlines() if ln.strip()), "")
        raw_items = re.split(r"[；;，,、\n]+", first_line)
        items: list[str] = []
        for item in raw_items:
            item = re.sub(r"^[\s•·\-–—]+|[\s。.．；;，,]+$", "", item).strip()
            if item and 1 <= len(item) <= 40 and item not in items:
                items.append(item)
        keywords = {"found": True, "count": len(items), "items": items[:12]}
        if not items:
            issues.append({"severity": "medium", "code": "keywords_count", "message": "识别到「关键词」标题，但没有读取到关键词，请用分号或逗号分隔列出 3–5 个关键词。"})
        elif len(items) < 3 or len(items) > 5:
            issues.append({"severity": "low", "code": "keywords_count", "message": f"识别到 {len(items)} 个关键词，常见要求为 3–5 个（以学校规范为准）。"})

    # 章节顺序：常见论文应先摘要、关键词，再绪论、方法、结果、结论；参考文献在正文之后。
    order_pairs = [("abstract", "keywords"), ("abstract", "intro"), ("intro", "methods"), ("methods", "results"), ("results", "conclusion"), ("discussion", "conclusion")]
    for left, right in order_pairs:
        li = detected.get(left, {}).get("index")
        ri = detected.get(right, {}).get("index")
        if li is not None and ri is not None and li > ri:
            labels = {s.key: s.label for s in _SECTIONS}
            issues.append({
                "severity": "medium", "code": "section_order",
                "message": f"章节顺序可能异常：「{labels.get(left, left)}」出现在「{labels.get(right, right)}」之后，请核对论文结构。",
            })
            break
    ref_idx = detected.get("references", {}).get("index")
    if ref_idx is not None:
        core_idxs = [detected.get(k, {}).get("index") for k in ("intro", "methods", "results", "discussion", "conclusion")]
        core_idxs = [i for i in core_idxs if i is not None]
        if core_idxs and ref_idx < max(core_idxs):
            issues.append({
                "severity": "high", "code": "section_order",
                "message": "「参考文献」出现在正文主体内容之前，请确认章节顺序与标题识别是否正确。",
            })
    return {"abstract": abstract, "keywords": keywords, "issues": issues}


def _analyze_writing(paragraphs: list[str], headings: list[dict[str, Any]]) -> dict[str, Any]:
    body_paras = [p.strip() for p in paragraphs if len(p.strip()) >= 8]
    heading_titles = {h.get("title", "").strip() for h in headings}
    content_paras = [p for p in body_paras if p not in heading_titles]
    if not content_paras:
        content_paras = body_paras
    para_lengths = [len(re.sub(r"\s", "", p)) for p in content_paras]
    long_paras = [p for p, n in zip(content_paras, para_lengths) if n > 600]
    avg_para = round(sum(para_lengths) / len(para_lengths), 1) if para_lengths else 0.0

    text_for_sentences = "\n".join(content_paras)
    raw_sentences = [s.strip() for s in re.split(r"[。！？!?；;]+|(?<=[A-Za-z0-9])\.\s+", text_for_sentences) if s.strip()]
    sent_lengths = [len(re.sub(r"\s", "", s)) for s in raw_sentences if len(re.sub(r"\s", "", s)) >= 4]
    avg_sent = round(sum(sent_lengths) / len(sent_lengths), 1) if sent_lengths else 0.0
    long_sent_ratio = round(sum(1 for n in sent_lengths if n > 55) / len(sent_lengths), 3) if sent_lengths else 0.0
    cv = 0.0
    if len(sent_lengths) >= 4 and avg_sent > 0:
        cv = round(statistics.pstdev(sent_lengths[:2000]) / avg_sent, 3)

    issues: list[dict[str, Any]] = []
    if len(long_paras) > max(1, int(len(content_paras) * 0.15)):
        issues.append({"severity": "low", "code": "long_paragraphs", "message": f"有 {len(long_paras)} 个段落超过 600 字，建议按论点拆分，提升可读性。", "sample": _citation_preview(long_paras[0], 90)})
    if sent_lengths and avg_sent > 46:
        issues.append({"severity": "medium", "code": "long_sentences", "message": f"平均句长约 {avg_sent} 字，长句偏多，建议拆分复合句。"})
    if sent_lengths and long_sent_ratio > 0.3:
        issues.append({"severity": "low", "code": "long_sentence_ratio", "message": f"超过 55 字的长句占 {round(long_sent_ratio * 100)}%，可适当精简。"})
    if len(headings) < 3:
        issues.append({"severity": "medium", "code": "few_headings", "message": "文档识别到的章节标题较少，建议使用清晰的章节标题层级（第一章 / 1.1 / 1.1.1）。"})

    # 重复段落
    counts: dict[str, int] = {}
    for p in content_paras:
        key = re.sub(r"\s+", "", p)
        if len(key) >= 30:
            counts[key] = counts.get(key, 0) + 1
    duplicates = {k: v for k, v in counts.items() if v > 1}

    # 口语化、空泛套话与绝对化表述：只做提示，不替用户改结论。
    style_hits: list[dict[str, Any]] = []
    for cat_key, cat_label, code, patterns in _STYLE_PATTERNS:
        combined = re.compile("|".join(patterns))
        samples: list[str] = []
        total_hits = 0
        keywords: list[str] = []
        for p in content_paras:
            for m in combined.finditer(p):
                total_hits += 1
                kw = m.group(0)
                if kw not in keywords:
                    keywords.append(kw)
                if len(samples) < 2:
                    a0 = max(0, m.start() - 16)
                    b0 = min(len(p), m.end() + 20)
                    samples.append(_citation_preview(p[a0:b0], 64))
        if total_hits:
            style_hits.append({
                "category": cat_key, "label": cat_label, "code": code,
                "count": total_hits, "keywords": keywords[:6], "samples": samples,
            })
            kws = "、".join(keywords[:4])
            if cat_key == "colloquial":
                sev, title = "medium", f"发现 {total_hits} 处口语化表达（{kws}），学术论文建议改为书面、客观的表述。"
            elif cat_key == "absolute":
                sev, title = "low", f"发现 {total_hits} 处绝对化/夸张表述（{kws}），建议改为有文献或数据支撑的限定表述。"
            else:
                sev, title = "low", f"发现 {total_hits} 处空泛套话或高频过渡语（{kws}），建议减少使用并结合具体论证。"
            issues.append({
                "severity": sev, "code": code, "message": title,
                "sample": samples[0] if samples else "",
            })
    style_penalty = 0.0
    for hit in style_hits:
        if hit["category"] == "colloquial":
            style_penalty += min(1.5, 0.5 * hit["count"])
        else:
            style_penalty += min(1.0, 0.4 * hit["count"])

    points = 0.0
    if sent_lengths and 12 <= avg_sent <= 42:
        points += 5.0
    elif sent_lengths and avg_sent <= 50:
        points += 3.0
    if para_lengths and 40 <= avg_para <= 320 and len(long_paras) <= max(2, len(content_paras) * 0.1):
        points += 5.0
    elif para_lengths:
        points += 2.0
    if sent_lengths and cv >= 0.28:
        points += 5.0
    elif sent_lengths:
        points += 2.5
    if len(headings) >= 5:
        points += 5.0
    elif len(headings) >= 2:
        points += 3.0
    points -= min(3.0, style_penalty)
    score = max(0.0, min(20.0, points))
    return {
        "score": round(score, 1),
        "max": 20,
        "paragraphCount": len(content_paras),
        "averageParagraphChars": avg_para,
        "longParagraphCount": len(long_paras),
        "averageSentenceChars": avg_sent,
        "longSentenceRatio": long_sent_ratio,
        "sentenceLengthVariation": cv,
        "headingCount": len(headings),
        "duplicateParagraphCount": len(duplicates),
        "styleHits": style_hits,
        "styleHitCount": sum(h["count"] for h in style_hits),
        "issues": issues,
        "highlights": [
            {"label": "正文段落", "value": f"{len(content_paras)} 段"},
            {"label": "平均段长", "value": f"{avg_para:g} 字"},
            {"label": "平均句长", "value": f"{avg_sent:g} 字"},
            {"label": "章节标题", "value": f"{len(headings)} 个"},
        ],
    }


_CAPTION_RE = re.compile(
    r"^\s*(图|表|Figure|Fig\.?|Table)\s*([0-9]{1,2}(?:[.．\-—][0-9]{1,2})?)[\s：:、.．]+(.{1,50})$",
    re.I,
)
_CAPTION_TAIL_RE = re.compile(r"^(?:报告|显示|表明|给出|列出|中|所示|可知|可见|说明|展示)")
_TABLE_MENTION_RE = re.compile(r"(?<![图表发列代外报])表\s*([0-9]{1,2}(?:[.．\-—][0-9]{1,2})?)")
_FIGURE_MENTION_RE = re.compile(r"(?<![地图试意企])图\s*([0-9]{1,2}(?:[.．\-—][0-9]{1,2})?)")


def _norm_caption_num(num: str) -> str:
    t = str(num or "").replace("．", ".").replace("—", "-")
    t = re.sub(r"(?<=\d)0+(?=\d)", "", t)
    return t.replace(".", "-")


def _analyze_figures_tables(paragraphs: list[str]) -> dict[str, Any]:
    """识别“表1 名称 / 图1 名称”式图表标题，核对正文引用、重复与跳号。"""
    captions: list[dict[str, Any]] = []
    caption_idxs: set[int] = set()
    for idx, raw in enumerate(paragraphs):
        p = re.sub(r"\s+", " ", raw or "").strip()
        if not p or len(p) > 64 or p.endswith(("。", "；", ";", "！", "!", "？", "?")):
            continue
        m = _CAPTION_RE.match(p)
        if not m:
            continue
        label_raw = m.group(1).lower()
        kind = "figure" if label_raw.startswith(("图", "fig")) else "table"
        tail = m.group(3).strip()
        if _CAPTION_TAIL_RE.match(tail):
            continue
        captions.append({
            "kind": kind, "label": "图" if kind == "figure" else "表",
            "number": _norm_caption_num(m.group(2)), "text": p[:80], "index": idx,
        })
        caption_idxs.add(idx)

    mentions: dict[str, set[str]] = {"table": set(), "figure": set()}
    for idx, raw in enumerate(paragraphs):
        if idx in caption_idxs:
            continue
        p = str(raw or "")
        for m in _TABLE_MENTION_RE.finditer(p):
            mentions["table"].add(_norm_caption_num(m.group(1)))
        for m in _FIGURE_MENTION_RE.finditer(p):
            mentions["figure"].add(_norm_caption_num(m.group(1)))

    caption_keys = [(c["kind"], c["number"]) for c in captions]
    caption_set = set(caption_keys)
    issues: list[dict[str, Any]] = []

    # 重复标题
    counts: dict[tuple[str, str], int] = {}
    for key in caption_keys:
        counts[key] = counts.get(key, 0) + 1
    dup_keys = [k for k, v in counts.items() if v > 1]
    if dup_keys:
        labels = "、".join(f"{'图' if k[0] == 'figure' else '表'}{k[1]}" for k in dup_keys[:6])
        issues.append({"severity": "medium", "code": "duplicate_captions", "message": f"发现重复的图表编号：{labels}。同一编号只能对应一个图表。"})

    # 正文引用了但没识别到标题
    for kind, kind_label in (("table", "表"), ("figure", "图")):
        missing = sorted(n for n in mentions[kind] if (kind, n) not in caption_set)
        if missing:
            sample = "、".join(f"{kind_label}{n}" for n in missing[:6])
            issues.append({
                "severity": "low", "code": "caption_missing",
                "message": f"正文提到了 {sample}，但未识别到对应图表标题。请确认图表已添加标题，标题格式建议为“{kind_label}1 名称”。",
                "sample": next((str(p)[:90] for p in paragraphs if re.search(rf"{kind_label}\s*{re.escape(missing[0].replace('-', '[-—．.]'))}", str(p or "")) and "。" in str(p)), ""),
            })

    # 有标题但正文从未引用
    unreferenced: list[tuple[str, str]] = []
    for key in caption_keys:
        if key[1] not in mentions[key[0]] and key not in unreferenced:
            unreferenced.append(key)
    if unreferenced:
        labels = "、".join(f"{'图' if k[0] == 'figure' else '表'}{k[1]}" for k in unreferenced[:6])
        issues.append({"severity": "low", "code": "caption_never_referenced", "message": f"以下图表有标题但正文未引用：{labels}。建议在正文中用“如{labels.split('、')[0]}所示”等方式明确引用。"})

    # 简单数字编号跳号（忽略“3-1”这种章节式编号）
    for kind, kind_label in (("table", "表"), ("figure", "图")):
        nums = [c["number"] for c in captions if c["kind"] == kind and c["number"].isdigit()]
        all_nums = [c["number"] for c in captions if c["kind"] == kind]
        if nums and all(n.isdigit() for n in all_nums) and len(set(nums)) >= 2:
            used = {int(n) for n in nums}
            gaps = sorted(set(range(1, max(used) + 1)) - used)
            if gaps:
                sample = "、".join(f"{kind_label}{n}" for n in gaps[:6])
                issues.append({"severity": "low", "code": "caption_number_gap", "message": f"{kind_label}编号可能跳号，缺少：{sample}。请核对图表编号是否连续。"})

    return {
        "captions": captions[:60],
        "mentioned": {"table": sorted(mentions["table"])[:60], "figure": sorted(mentions["figure"])[:60]},
        "issues": issues,
    }


def _analyze_compliance(paragraphs: list[str], title_hint: str) -> dict[str, Any]:
    joined = "\n".join(paragraphs)
    placeholder_hits: list[dict[str, Any]] = []
    for m in _PLACEHOLDER_RE.finditer(joined):
        kw = re.sub(r"\s+", " ", m.group(0)).strip()
        start = max(0, m.start() - 18)
        end = min(len(joined), m.end() + 24)
        sample = re.sub(r"\s+", " ", joined[start:end]).strip()
        existing = next((h for h in placeholder_hits if h["keyword"].lower() == kw.lower()), None)
        if existing:
            existing["count"] += 1
        else:
            placeholder_hits.append({"keyword": kw, "count": 1, "sample": _citation_preview(sample, 90)})
    empty_brackets = len(_EMPTY_BRACKET_RE.findall(joined))
    counts: dict[str, int] = {}
    for p in paragraphs:
        key = re.sub(r"\s+", "", p)
        if len(key) >= 30:
            counts[key] = counts.get(key, 0) + 1
    duplicates = sum(v - 1 for v in counts.values() if v > 1)
    figures_tables = _analyze_figures_tables(paragraphs)
    ft_issues = figures_tables["issues"]
    if figures_tables["captions"] or figures_tables["mentioned"]["table"] or figures_tables["mentioned"]["figure"]:
        ft_detail = f"识别到 {len(figures_tables['captions'])} 个图表标题；{ft_issues[0]['message']}" if ft_issues else f"识别到 {len(figures_tables['captions'])} 个图表标题，正文引用编号一致"
    else:
        ft_detail = "未检测到图表标题与正文引用（如论文含图表，请将标题写为“表1 名称 / 图1 名称”）"
    checks = [
        {"code": "placeholders", "label": "无未完成占位符", "passed": not placeholder_hits, "count": sum(h["count"] for h in placeholder_hits), "detail": "检测到待填写、待补充、TODO、XXX 等占位内容" if placeholder_hits else "未发现常见占位符"},
        {"code": "duplicate_paragraphs", "label": "无重复粘贴段落", "passed": duplicates == 0, "count": duplicates, "detail": f"发现 {duplicates} 处重复段落，请检查是否误粘贴" if duplicates else "未发现重复段落"},
        {"code": "empty_brackets", "label": "无空括号 / 空引用位", "passed": empty_brackets == 0, "count": empty_brackets, "detail": f"发现 {empty_brackets} 处空括号，可能遗漏引用编号或内容" if empty_brackets else "未发现空括号"},
        {"code": "figures_tables", "label": "图表编号与正文引用一致", "passed": not ft_issues, "count": len(ft_issues), "detail": ft_detail},
        {"code": "title_hint", "label": "可识别论文标题", "passed": bool(title_hint), "count": 0, "detail": "已识别标题线索" if title_hint else "未在开头识别到明显标题，请确认封面/标题格式"},
    ]
    points = 15.0
    if placeholder_hits:
        points -= 6.0
    if duplicates:
        points -= 4.0
    if empty_brackets:
        points -= 2.0
    if ft_issues:
        points -= min(3.0, 1.2 * len(ft_issues))
    if not title_hint:
        points -= 1.0
    score = max(0.0, min(15.0, points))
    return {
        "score": round(score, 1),
        "max": 15,
        "placeholderHits": placeholder_hits[:12],
        "emptyBracketCount": empty_brackets,
        "duplicateParagraphCount": duplicates,
        "figuresTables": figures_tables,
        "checks": checks,
    }


def _grade(score: int) -> str:
    if score >= 85:
        return "规范良好"
    if score >= 70:
        return "基本规范"
    if score >= 55:
        return "需要完善"
    return "重点修改"


def preflight_text(
    text: str,
    paragraphs: list[str] | None = None,
    *,
    filename: str | None = None,
    source_format: str = "txt",
    headings: list[dict[str, Any]] | None = None,
    word_count: int | None = None,
    page_count: int | None = None,
    title_hint: str = "",
) -> dict[str, Any]:
    """对已提取的论文文本做结构与规范体检（纯计算，无 I/O）。"""
    paras = [re.sub(r"\s+", " ", str(p or "")).strip() for p in (paragraphs if paragraphs is not None else split_paragraphs(text))]
    paras = [p for p in paras if p]
    if not paras and text.strip():
        paras = [text.strip()]
    all_text = text if text else "\n".join(paras)
    heading_list = list(headings or [])
    if not heading_list and source_format in {"markdown", "md"}:
        heading_list = _markdown_headings(all_text)
    if len(heading_list) < 2 and source_format != "docx":
        detected = _detect_headings(paras)
        if detected:
            heading_list = detected
    elif not heading_list:
        heading_list = _detect_headings(paras)

    expected, detected = _detect_sections(paras, heading_list)
    stop_indexes = {hit["index"] for hit in detected.values()}
    for entry in expected:
        hit = detected.get(entry["key"])
        entry["chars"] = _section_word_count(paras, hit["index"], stop_indexes) if hit else 0
    present_required = sum(1 for e in expected if e["required"] and e["found"])
    present_optional = sum(1 for e in expected if not e["required"] and e["found"])
    total_required = sum(1 for e in expected if e["required"])
    total_optional = sum(1 for e in expected if not e["required"])
    outline = _build_outline(paras, heading_list, detected)
    structure_quality = _analyze_structure_quality(paras, expected, detected, heading_list)
    struct_issues = structure_quality["issues"]
    numbered_headings = sum(1 for h in heading_list if _NUMBERING_PREFIX_RE.match(h["title"]))
    outline_quality = 0
    if len(heading_list) >= 2:
        outline_quality += 2
    if len(heading_list) >= 5:
        outline_quality += 2
    if heading_list and (numbered_headings / len(heading_list) >= 0.5 or present_required + present_optional >= 6):
        outline_quality += 2
    struct_points = 0.0
    if total_required:
        struct_points += 28.0 * present_required / total_required
    if total_optional:
        struct_points += 6.0 * present_optional / total_optional
    struct_points += min(6.0, float(outline_quality))
    struct_penalty = 0.0
    for it in struct_issues:
        if it["code"] == "abstract_short":
            struct_penalty += 1.5
        elif it["code"] == "abstract_long":
            struct_penalty += 0.5
        elif it["code"] == "keywords_count":
            struct_penalty += 1.0
        elif it["code"] == "section_order":
            struct_penalty += 2.0
    struct_score = round(max(0.0, min(40.0, struct_points - min(6.0, struct_penalty))), 1)

    ref_index = detected.get("references", {}).get("index") if detected.get("references") else None
    citations = _analyze_citations(paras, all_text, ref_index)
    writing = _analyze_writing(paras, heading_list)
    compliance = _analyze_compliance(paras, title_hint)
    total_score = int(round(struct_score + citations["score"] + writing["score"] + compliance["score"]))
    total_score = max(0, min(100, total_score))
    grade = _grade(total_score)

    missing = [
        {"key": e["key"], "label": e["label"], "required": e["required"], "hint": _SECTION_HINTS[e["key"]].hint}
        for e in expected if not e["found"]
    ]
    struct_summary = f"识别到 {sum(1 for e in expected if e['found'])}/{len(expected)} 个常见章节"
    abs_info = structure_quality["abstract"]
    kw_info = structure_quality["keywords"]
    if abs_info.get("found"):
        struct_summary += f" · 英文摘要 {abs_info['words']} 词" if abs_info.get("isEnglish") else f" · 摘要 {abs_info['chars']} 字"
    if kw_info.get("found"):
        struct_summary += f" · 关键词 {kw_info['count']} 个"
    ft_problem = bool(compliance.get("figuresTables", {}).get("issues"))
    if compliance["placeholderHits"] or compliance["duplicateParagraphCount"]:
        compliance_summary = "发现待清理的占位或重复内容"
    elif ft_problem:
        compliance_summary = "图表编号或正文引用需核对"
    else:
        compliance_summary = "未发现占位、重复或图表引用问题"
    dimensions = [
        {"key": "structure", "label": "论文结构", "score": struct_score, "max": 40, "summary": struct_summary},
        {"key": "citations", "label": "引用规范", "score": citations["score"], "max": 25, "summary": f"{citations['referenceCount']} 条参考文献 · {citations['inTextCitationCount']} 处引用标注"},
        {"key": "writing", "label": "行文规范", "score": writing["score"], "max": 20, "summary": f"{writing['paragraphCount']} 段 · 平均段长 {writing['averageParagraphChars']:g} 字"},
        {"key": "compliance", "label": "学术规范", "score": compliance["score"], "max": 15, "summary": compliance_summary},
    ]

    actions: list[dict[str, Any]] = []
    for item in missing:
        if item["required"]:
            actions.append({"severity": "high", "title": f"补全「{item['label']}」章节", "detail": item["hint"], "ctaLabel": "查看排版规则", "ctaHref": "#/format"})
        else:
            actions.append({"severity": "medium", "title": f"考虑补充「{item['label']}」", "detail": item["hint"], "ctaLabel": "查看排版规则", "ctaHref": "#/format"})
    for issue in struct_issues:
        actions.append({
            "severity": issue["severity"],
            "title": _ACTION_TITLES.get(issue["code"], "优化论文结构"),
            "detail": issue["message"],
            "ctaLabel": "",
            "ctaHref": "",
        })
    for issue in citations["issues"]:
        ref_codes = {
            "references_missing", "missing_type_marker", "reference_not_cited", "cited_but_missing",
            "mixed_citation_style", "duplicate_references", "reference_number_gap", "citation_order",
        }
        if issue["code"] in ref_codes:
            href, label = "#/refs", "打开参考文献工坊"
        elif issue["code"] == "in_text_citations_missing":
            href, label = "#/home", "去检测工作台"
        else:
            href, label = "#/home", "继续检测"
        title = _ACTION_TITLES.get(issue["code"], issue["message"][:22])
        actions.append({"severity": issue["severity"], "title": title, "detail": issue["message"] + (f" 示例：{issue['sample']}" if issue.get("sample") else ""), "ctaLabel": label, "ctaHref": href})
    if compliance["placeholderHits"]:
        words = "、".join(h["keyword"] for h in compliance["placeholderHits"][:5])
        actions.append({"severity": "high", "title": "清理未完成占位内容", "detail": f"发现占位符：{words}。提交前请逐处替换为正式内容。", "ctaLabel": "去辅助改写", "ctaHref": "#/rewrite"})
    if compliance["duplicateParagraphCount"]:
        actions.append({"severity": "medium", "title": "检查重复段落", "detail": f"发现 {compliance['duplicateParagraphCount']} 处完全重复的非空长段落，可能是误粘贴。", "ctaLabel": "去辅助改写", "ctaHref": "#/rewrite"})
    if compliance["emptyBracketCount"]:
        actions.append({"severity": "medium", "title": "补齐空括号 / 空引用位", "detail": f"发现 {compliance['emptyBracketCount']} 处空括号，可能遗漏引用编号或内容。", "ctaLabel": "查看排版规则", "ctaHref": "#/format"})
    for issue in writing["issues"]:
        actions.append({"severity": issue["severity"], "title": _ACTION_TITLES.get(issue["code"], "优化行文"), "detail": issue["message"] + (f" 示例：{issue['sample']}" if issue.get("sample") else ""), "ctaLabel": "去辅助改写", "ctaHref": "#/rewrite"})
    for issue in compliance.get("figuresTables", {}).get("issues", []):
        actions.append({
            "severity": issue["severity"],
            "title": _ACTION_TITLES.get(issue["code"], "核对图表编号"),
            "detail": issue["message"] + (f" 示例：{issue['sample']}" if issue.get("sample") else ""),
            "ctaLabel": "",
            "ctaHref": "",
        })
    if not actions:
        actions.append({"severity": "low", "title": "基础规范检查通过，建议继续做四维检测", "detail": "结构、引用与行文基础项未发现明显问题；可继续进行公共库代理、公开学术源、自建库与 AIGC 预检。", "ctaLabel": "去检测", "ctaHref": "#/home"})
    else:
        actions.append({"severity": "low", "title": "完成修改后继续做四维检测", "detail": "免费体检只覆盖结构与规范；查重与 AIGC 预检需要到检测工作台上传原文。", "ctaLabel": "去检测", "ctaHref": "#/home"})
    sev_rank = {"high": 0, "medium": 1, "low": 2}
    actions.sort(key=lambda a: sev_rank.get(a["severity"], 3))
    for i, a in enumerate(actions, 1):
        a["priority"] = i

    report = {
        "engineVersion": ENGINE_VERSION,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "file": {
            "name": mask_filename(filename or "") or "未命名文档",
            "format": source_format,
            "wordCount": int(word_count if word_count is not None else len(re.sub(r"\s", "", all_text))),
            "charCount": len(all_text),
            "paragraphCount": len(paras),
            "pageCount": page_count,
            "titleHint": title_hint,
        },
        "score": total_score,
        "grade": grade,
        "summary": f"综合得分 {total_score}/100（{grade}）。结构 {struct_score}/40、引用 {citations['score']}/25、行文 {writing['score']}/20、学术规范 {compliance['score']}/15。",
        "dimensions": dimensions,
        "structure": {
            "score": struct_score,
            "max": 40,
            "presentCount": sum(1 for e in expected if e["found"]),
            "expectedCount": len(expected),
            "sections": expected,
            "missing": missing,
            "outline": outline,
            "headingCount": len(heading_list),
            "numberedHeadingCount": numbered_headings,
            "abstract": structure_quality["abstract"],
            "keywords": structure_quality["keywords"],
            "issues": struct_issues,
        },
        "citations": citations,
        "writing": writing,
        "compliance": compliance,
        "actions": actions[:20],
        "disclaimer": "论文体检为免费、本地启发式结构与规范预检，不读取外部数据库、不替代学校审查、正式查重或 AIGC 检测结论，所有结果需人工复核。",
    }
    report["markdown"] = render_preflight_markdown(report)
    return report


def preflight_document(data: bytes, filename: str, *, max_bytes: int | None = None) -> dict[str, Any]:
    """解析上传文件（仅内存）并生成论文体检报告。"""
    kwargs: dict[str, Any] = {}
    if max_bytes is not None:
        kwargs["max_bytes"] = max_bytes
    parsed: ParsedDocument = parse_document(data, filename, **kwargs)
    ext = (filename.rsplit(".", 1)[-1] if "." in (filename or "") else "").lower()
    headings: list[dict[str, Any]] = []
    if ext == "docx":
        headings = _docx_headings(data)
    elif ext in {"md", "markdown"}:
        headings = _markdown_headings(parsed.text)
    return preflight_text(
        parsed.text,
        parsed.paragraphs,
        filename=filename,
        source_format=parsed.source_format,
        headings=headings,
        word_count=parsed.word_count,
        page_count=parsed.page_count,
        title_hint=parsed.title_hint,
    )


def render_preflight_markdown(report: dict[str, Any]) -> str:
    f = report.get("file") or {}
    lines = [
        "# PaperForge 论文体检报告",
        "",
        f"- 文件：{f.get('name', '—')}（{f.get('format', '—')}，约 {f.get('wordCount', 0)} 字）",
        f"- 综合得分：**{report.get('score', 0)} / 100**（{report.get('grade', '—')}）",
        f"- 生成时间：{report.get('generatedAt', '—')}",
        "",
        "## 一、维度得分",
        "",
        "| 维度 | 得分 | 满分 | 说明 |",
        "| --- | ---: | ---: | --- |",
    ]
    for d in report.get("dimensions", []):
        lines.append(f"| {d['label']} | {d['score']:g} | {d['max']} | {d['summary']} |")
    st = report.get("structure", {})
    lines += ["", "## 二、论文结构", "", f"识别到 {st.get('presentCount', 0)}/{st.get('expectedCount', 0)} 个常见章节。", ""]
    for sec in st.get("sections", []):
        mark = "✅" if sec.get("found") else ("⚠️" if not sec.get("required") else "❌")
        need = "必需" if sec.get("required") else "建议"
        lines.append(f"- {mark} {sec['label']}（{need}）" + (f"：{sec.get('heading')}" if sec.get("found") else "：未识别到"))
    abs_info = st.get("abstract") or {}
    kw_info = st.get("keywords") or {}
    if abs_info.get("found") or kw_info.get("found"):
        lines.append("")
        if abs_info.get("found"):
            lines.append(f"- 摘要：{'英文约 ' + str(abs_info.get('words', 0)) + ' 词' if abs_info.get('isEnglish') else '约 ' + str(abs_info.get('chars', 0)) + ' 字'}；英文摘要{'已配套' if abs_info.get('englishPresent') else '未识别到'}")
        if kw_info.get("found"):
            lines.append(f"- 关键词：{kw_info.get('count', 0)} 个" + (f"（{'；'.join(kw_info.get('items', [])[:8])}）" if kw_info.get("items") else ""))
    for it in st.get("issues") or []:
        lines.append(f"- [{it['severity']}] {it['message']}")
    outline = st.get("outline") or []
    if outline:
        lines += ["", "### 章节大纲", ""]
        for h in outline[:20]:
            lines.append(f"- {'  ' * (int(h.get('level', 1)) - 1)}{h['title']}（约 {h.get('wordCount', 0)} 字）")
    ci = report.get("citations", {})
    lines += [
        "", "## 三、引用与参考文献", "",
        f"- 参考文献条目：{ci.get('referenceCount', 0)} 条（含文献类型标识 {ci.get('withTypeMarker', 0)} 条、含年份 {ci.get('withYear', 0)} 条）",
        f"- 正文引用标注：{ci.get('inTextCitationCount', 0)} 处（编号引用 {ci.get('numberedCitationCount', 0)} 处、作者-年份 {ci.get('authorYearCitationCount', 0)} 处）",
    ]
    if ci.get("missingReferences"):
        lines.append(f"- 正文引用但文献表缺失：{', '.join(f'[{n}]' for n in ci['missingReferences'][:20])}")
    if ci.get("unusedReferences"):
        lines.append(f"- 文献表列出的疑似未引用编号：{', '.join(f'[{n}]' for n in ci['unusedReferences'][:20])}")
    if ci.get("issues"):
        lines += ["", "问题提示：", ""]
        for it in ci["issues"]:
            lines.append(f"- [{it['severity']}] {it['message']}" + (f"（示例：{it['sample']}）" if it.get("sample") else ""))
    wr = report.get("writing", {})
    lines += ["", "## 四、行文规范", "", " / ".join(f"{h['label']}：{h['value']}" for h in wr.get("highlights", [])), ""]
    for hit in wr.get("styleHits") or []:
        lines.append(f"- 表达提示 · {hit.get('label')}：{hit.get('count')} 处（{'、'.join(hit.get('keywords', []))}）")
    for it in wr.get("issues", []):
        lines.append(f"- [{it['severity']}] {it['message']}")
    co = report.get("compliance", {})
    lines += ["", "## 五、学术规范", ""]
    for check in co.get("checks", []):
        lines.append(f"- {'✅' if check['passed'] else '⚠️'} {check['label']}：{check['detail']}")
    ft = co.get("figuresTables") or {}
    if ft.get("captions"):
        lines.append("")
        lines.append("识别到的图表标题：" + "；".join(f"{c.get('label')}{c.get('number')} {c.get('text', '')}" for c in ft.get("captions", [])[:10]))
    lines += ["", "## 六、优先修改清单", ""]
    for a in report.get("actions", []):
        lines.append(f"{a['priority']}. **{a['title']}**（{a['severity']}）— {a['detail']}")
    lines += ["", "---", "", f"> {report.get('disclaimer', '')}", ""]
    return "\n".join(lines)
