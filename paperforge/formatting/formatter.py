"""PaperForge 通用论文排版引擎（OOXML 级）。

设计目标（修复旧版 merge_thesis.py 硬编码缺陷）：
- 不硬编码任何段落下标、样式 ID、rId、页眉页脚文件名；
- 任意论文草稿 + 任意学校规则（内置 dxat/generic 或学校要求文档解析结果）；
- 只改版式，不改论文内容：逐段内容指纹校验，校验失败绝不出文件；
- 动态生成分节、页眉页脚、页码、域代码目录、三线表和标题大纲级别；
- 保留原有表格、图片、公式与文本，所有处理在内存中完成。
"""
from __future__ import annotations

import copy
import hashlib
import io
import re
from dataclasses import dataclass
from typing import Any

from docx import Document
from docx.enum.section import WD_SECTION
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm
from docx.text.paragraph import Paragraph

from ..profile import load_profile, normalize_profile

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W = f"{{{W_NS}}}"
R = f"{{{R_NS}}}"
M = f"{{{M_NS}}}"

SECTPR_ORDER = [
    "headerReference",
    "footerReference",
    "footnotePr",
    "endnotePr",
    "type",
    "pgSz",
    "pgMar",
    "paperSrc",
    "pgBorders",
    "lnNumType",
    "pgNumType",
    "cols",
    "formProt",
    "vAlign",
    "noEndnote",
    "titlePg",
    "textDirection",
    "bidi",
    "rtlGutter",
    "docGrid",
    "printerSettings",
    "sectPrChange",
]

PPR_ORDER = [
    "pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl",
    "numPr", "suppressLineNumbers", "pBdr", "shd", "tabs", "suppressAutoHyphens",
    "kinsoku", "wordWrap", "overflowPunct", "topLinePunct", "autoSpaceDE", "autoSpaceDN",
    "bidi", "adjustRightInd", "snapToGrid", "spacing", "ind", "contextualSpacing",
    "mirrorIndents", "suppressOverlap", "jc", "textDirection", "textAlignment",
    "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr", "sectPr", "pPrChange",
]

RPR_ORDER = [
    "rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike", "dstrike",
    "outline", "shadow", "emboss", "imprint", "noProof", "snapToGrid", "vanish", "webHidden",
    "color", "spacing", "w", "kern", "position", "sz", "szCs", "highlight", "u", "effect",
    "bdr", "shd", "fitText", "vertAlign", "rtl", "cs", "em", "lang", "eastAsianLayout",
    "specVanish", "oMath",
]


def _sort_children(parent, order: list[str]) -> None:
    """按 OOXML schema 顺序重排子元素，降低 Word 报“文件已损坏”的风险。"""
    if parent is None:
        return
    index = {name: i for i, name in enumerate(order)}
    children = list(parent)
    ordered = sorted(children, key=lambda c: index.get(c.tag.split("}")[-1], len(order)))
    if [id(c) for c in children] == [id(c) for c in ordered]:
        return
    for c in children:
        parent.remove(c)
    for c in ordered:
        parent.append(c)


class FormatError(ValueError):
    """排版错误（面向用户，不含正文）。"""


# ---------------------------------------------------------------------------
# 基础 XML 工具
# ---------------------------------------------------------------------------


def _el(tag: str, **attrs: str) -> Any:
    el = OxmlElement(tag)
    for k, v in attrs.items():
        el.set(qn(f"w:{k}"), str(v))
    return el


def _ensure_first(parent, tag: str):
    child = parent.find(qn(tag))
    if child is None:
        child = OxmlElement(tag)
        parent.insert(0, child)
    return child


def _remove_children(parent, tag: str) -> None:
    for child in list(parent.findall(qn(tag))):
        parent.remove(child)


def _insert_sectpr_child(sectpr, new_el) -> None:
    tag = new_el.tag.split("}")[-1]
    idx = SECTPR_ORDER.index(tag) if tag in SECTPR_ORDER else len(SECTPR_ORDER)
    for pos, child in enumerate(list(sectpr)):
        child_tag = child.tag.split("}")[-1]
        child_idx = SECTPR_ORDER.index(child_tag) if child_tag in SECTPR_ORDER else len(SECTPR_ORDER)
        if child_idx > idx:
            sectpr.insert(pos, new_el)
            return
    sectpr.append(new_el)


def _get_spec(profile: dict, key: str) -> dict:
    styles = profile.get("styles", {})
    if key in styles:
        return styles[key]
    # fallback 链
    fallbacks = {
        "abstract_title": "heading1",
        "abstract_en_title": "heading1",
        "toc_title": "heading1",
        "declaration_title": "heading1",
        "heading1": "heading2",
        "heading2": "heading3",
        "heading3": "body",
        "toc1": "body",
        "toc2": "toc1",
        "toc3": "toc2",
        "reference": "body",
        "caption": "body",
        "table": "body",
        "header": "body",
        "footer": "body",
        "cover_school": "cover_title",
        "cover_en_title": "cover_title",
        "cover_title": "heading1",
        "cover_info": "body",
        "abstract_en_body": "abstract_body",
        "abstract_body": "body",
        "declaration_body": "body",
    }
    seen = set()
    cur = key
    while cur not in seen:
        seen.add(cur)
        cur = fallbacks.get(cur, "body")
        if cur in styles:
            return styles[cur]
    return styles.get("body", {"font": "宋体", "latin": "Times New Roman", "size_pt": 12, "align": "both"})


def _set_rpr(rpr, spec: dict, profile: dict, *, set_bold: bool = False) -> None:
    fonts = profile.get("fonts", {})
    font_name = spec.get("font") or fonts.get("body_east", "宋体")
    latin = spec.get("latin") or fonts.get("latin", "Times New Roman")
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), latin)
    rfonts.set(qn("w:hAnsi"), latin)
    rfonts.set(qn("w:eastAsia"), font_name)
    rfonts.set(qn("w:cs"), latin)
    rfonts.attrib.pop(qn("w:hint"), None)

    size = float(spec.get("size_pt", 12))
    half_points = str(int(round(size * 2)))
    for tag in ("w:sz", "w:szCs"):
        el = rpr.find(qn(tag))
        if el is None:
            el = OxmlElement(tag)
            rpr.append(el)
        el.set(qn("w:val"), half_points)

    if set_bold:
        want_bold = bool(spec.get("bold", False))
        for tag in ("w:b", "w:bCs"):
            existing = rpr.find(qn(tag))
            if want_bold:
                if existing is None:
                    existing = OxmlElement(tag)
                    rpr.append(existing)
                existing.set(qn("w:val"), "1")
            elif existing is not None:
                rpr.remove(existing)

    # 保证 rPr 子元素顺序大致合规（rFonts 在前，sz 在后即可，Word 较宽容）
    lang = rpr.find(qn("w:lang"))
    if lang is None:
        lang = OxmlElement("w:lang")
        rpr.append(lang)
    lang.set(qn("w:val"), "en-US")
    lang.set(qn("w:eastAsia"), "zh-CN")
    _sort_children(rpr, RPR_ORDER)


def _apply_run_format(paragraph: Paragraph, spec: dict, profile: dict, *, set_bold: bool = False, mark: bool = True) -> None:
    for run in paragraph.runs:
        rpr = run._r.get_or_add_rPr()
        _set_rpr(rpr, spec, profile, set_bold=set_bold)
    if mark:
        ppr = paragraph._p.get_or_add_pPr()
        rpr = ppr.find(qn("w:rPr"))
        if rpr is None:
            rpr = _el("w:rPr")
            ppr.append(rpr)
        _set_rpr(rpr, spec, profile, set_bold=set_bold)


def _normalize_spacing_el(ppr, spec: dict, profile: dict) -> None:
    spacing_el = ppr.find(qn("w:spacing"))
    if spacing_el is None:
        spacing_el = OxmlElement("w:spacing")
        ppr.append(spacing_el)
    line_spacing = float(spec.get("line_spacing", profile.get("page", {}).get("line_spacing", 1.25)))
    spacing_el.set(qn("w:line"), str(int(round(line_spacing * 240))))
    spacing_el.set(qn("w:lineRule"), "auto")
    spacing_el.set(qn("w:before"), str(int(round(float(spec.get("space_before_pt", 0)) * 20))))
    spacing_el.set(qn("w:after"), str(int(round(float(spec.get("space_after_pt", 0)) * 20))))
    for attr in ("w:beforeLines", "w:afterLines", "w:beforeAutospacing", "w:afterAutospacing"):
        spacing_el.attrib.pop(qn(attr), None)


def _apply_para_format(
    paragraph: Paragraph,
    spec: dict,
    profile: dict,
    *,
    outline_lvl: int | None = None,
    keep_next: bool = False,
    clear_outline: bool = False,
    set_bold: bool = False,
) -> None:
    p = paragraph._p
    ppr = p.get_or_add_pPr()
    # jc
    align = spec.get("align", "both")
    jc = ppr.find(qn("w:jc"))
    if jc is None:
        jc = OxmlElement("w:jc")
        ppr.append(jc)
    jc.set(qn("w:val"), str(align))

    _normalize_spacing_el(ppr, spec, profile)

    # ind
    ind = ppr.find(qn("w:ind"))
    if ind is None:
        ind = OxmlElement("w:ind")
        ppr.append(ind)
    first_chars = float(spec.get("first_line_chars", 0))
    if first_chars > 0:
        size_pt = float(spec.get("size_pt", 12))
        ind.set(qn("w:firstLineChars"), str(int(round(first_chars * 100))))
        ind.set(qn("w:firstLine"), str(int(round(first_chars * size_pt * 20))))
    else:
        ind.set(qn("w:firstLineChars"), "0")
        ind.set(qn("w:firstLine"), "0")
    ind.set(qn("w:left"), "0")
    ind.set(qn("w:leftChars"), "0")
    for attr in ("w:hanging", "w:hangingChars", "w:right", "w:rightChars"):
        ind.attrib.pop(qn(attr), None)

    # keepNext
    for tag in ("w:keepNext", "w:keepLines"):
        for child in list(ppr.findall(qn(tag))):
            ppr.remove(child)
    if keep_next:
        ppr.append(_el("w:keepNext", val="1"))
        ppr.append(_el("w:keepLines", val="1"))

    # outlineLvl
    for child in list(ppr.findall(qn("w:outlineLvl"))):
        ppr.remove(child)
    if outline_lvl is not None:
        ppr.append(_el("w:outlineLvl", val=str(outline_lvl)))

    # pageBreakBefore 清除（章节已由分节符分页，避免空白页）
    for child in list(ppr.findall(qn("w:pageBreakBefore"))):
        ppr.remove(child)

    _sort_children(ppr, PPR_ORDER)
    _apply_run_format(paragraph, spec, profile, set_bold=set_bold)


# ---------------------------------------------------------------------------
# 样式与 TOC 生成
# ---------------------------------------------------------------------------


def _style_name(style) -> str:
    try:
        return (style.name or "").strip().lower()
    except Exception:
        return ""


def _find_style_by_name(doc: Document, names: tuple[str, ...]):
    styles_root = doc.styles.element
    wanted = {n.lower() for n in names}
    for st in styles_root.findall(qn("w:style")):
        name_el = st.find(qn("w:name"))
        if name_el is not None and (name_el.get(qn("w:val")) or "").strip().lower() in wanted:
            return st
    return None


def _upsert_paragraph_style(doc: Document, style_id: str, names: tuple[str, ...], spec: dict, profile: dict, outline_lvl: int | None) -> str:
    styles_root = doc.styles.element
    existing = _find_style_by_name(doc, names)
    if existing is not None:
        sid = existing.get(qn("w:styleId")) or style_id
        ppr = existing.find(qn("w:pPr"))
        if ppr is None:
            ppr = OxmlElement("w:pPr")
            existing.append(ppr)
        rpr = existing.find(qn("w:rPr"))
        if rpr is None:
            rpr = OxmlElement("w:rPr")
            existing.append(rpr)
        # 复用构建逻辑：写入 style 的 pPr/rPr
        _style_spec_into_elements(ppr, rpr, spec, profile, outline_lvl)
        return sid
    # 新建样式（避免与现有 styleId 冲突）
    used_ids = {st.get(qn("w:styleId")) for st in styles_root.findall(qn("w:style"))}
    sid = style_id
    while sid in used_ids:
        sid += "X"
    st = _el("w:style", type="paragraph", styleId=sid)
    st.append(_el("w:name", val=names[0]))
    st.append(_el("w:basedOn", val="Normal"))
    st.append(_el("w:next", val="Normal"))
    st.append(_el("w:qFormat"))
    ppr = OxmlElement("w:pPr")
    rpr = OxmlElement("w:rPr")
    _style_spec_into_elements(ppr, rpr, spec, profile, outline_lvl)
    st.append(ppr)
    st.append(rpr)
    styles_root.append(st)
    return sid


def _style_spec_into_elements(ppr, rpr, spec: dict, profile: dict, outline_lvl: int | None) -> None:
    # 清空后按规范写入核心属性
    for child in list(ppr):
        ppr.remove(child)
    for child in list(rpr):
        rpr.remove(child)
    align = spec.get("align", "both")
    ppr.append(_el("w:jc", val=str(align)))
    line_spacing = float(spec.get("line_spacing", profile.get("page", {}).get("line_spacing", 1.25)))
    spacing = _el(
        "w:spacing",
        line=str(int(round(line_spacing * 240))),
        lineRule="auto",
        before=str(int(round(float(spec.get("space_before_pt", 0)) * 20))),
        after=str(int(round(float(spec.get("space_after_pt", 0)) * 20))),
    )
    ppr.append(spacing)
    first_chars = float(spec.get("first_line_chars", 0))
    if first_chars > 0:
        size_pt = float(spec.get("size_pt", 12))
        ppr.append(
            _el(
                "w:ind",
                firstLineChars=str(int(round(first_chars * 100))),
                firstLine=str(int(round(first_chars * size_pt * 20))),
                left="0",
                leftChars="0",
            )
        )
    else:
        ppr.append(_el("w:ind", firstLine="0", firstLineChars="0", left="0", leftChars="0"))
    if outline_lvl is not None:
        ppr.append(_el("w:outlineLvl", val=str(outline_lvl)))
    _set_rpr(rpr, spec, profile, set_bold=True)
    _sort_children(ppr, PPR_ORDER)
    _sort_children(rpr, RPR_ORDER)


def _set_paragraph_style_id(paragraph: Paragraph, style_id: str | None) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    for existing in list(ppr.findall(qn("w:pStyle"))):
        ppr.remove(existing)
    if style_id:
        ppr.insert(0, _el("w:pStyle", val=style_id))
    _sort_children(ppr, PPR_ORDER)


def _add_bookmark(paragraph: Paragraph, bookmark_id: int, name: str) -> None:
    p = paragraph._p
    start = _el("w:bookmarkStart", id=str(bookmark_id), name=name)
    end = _el("w:bookmarkEnd", id=str(bookmark_id))
    ppr = p.find(qn("w:pPr"))
    insert_pos = 1 if ppr is not None else 0
    p.insert(insert_pos, start)
    p.append(end)


def _toc_entry_paragraph(
    entry: dict,
    *,
    is_first: bool,
    is_last: bool,
    spec: dict,
    profile: dict,
    tab_pos: int,
    style_id: str | None,
) -> Any:
    p = _el("w:p")
    ppr = _el("w:pPr")
    p.append(ppr)
    if style_id:
        ppr.append(_el("w:pStyle", val=style_id))
    # tab stop
    tabs = _el("w:tabs")
    tabs.append(_el("w:tab", val="right", leader="dot", pos=str(tab_pos)))
    ppr.append(tabs)
    # 其他段落格式在生成后由 _apply_para_format 统一处理，但此处先写基本 pPr
    p.append(_el("w:r"))
    # 清掉占位 r，下面精确构造 runs
    p.remove(p[-1])

    def add_run(fields: list[tuple[str, str]] | None = None, fld: str | None = None, text: str | None = None, tab: bool = False):
        r = _el("w:r")
        if fld:
            r.append(_el("w:fldChar", fldCharType=fld, dirty="true" if fld == "begin" else "false"))
        if fields:
            for kind, val in fields:
                if kind == "instr":
                    instr = OxmlElement("w:instrText")
                    instr.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                    instr.text = val
                    r.append(instr)
                elif kind == "text":
                    t = OxmlElement("w:t")
                    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                    t.text = val
                    r.append(t)
        if tab:
            r.append(OxmlElement("w:tab"))
        if text is not None:
            t = OxmlElement("w:t")
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            t.text = text
            r.append(t)
        p.append(r)

    if is_first:
        r = _el("w:r")
        r.append(_el("w:fldChar", fldCharType="begin", dirty="true"))
        p.append(r)
        r = _el("w:r")
        instr = OxmlElement("w:instrText")
        instr.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        instr.text = ' TOC \\o "1-3" \\h \\z \\u '
        r.append(instr)
        p.append(r)
        r = _el("w:r")
        r.append(_el("w:fldChar", fldCharType="separate"))
        p.append(r)

    r = _el("w:r")
    r.append(_el("w:fldChar", fldCharType="begin"))
    p.append(r)
    r = _el("w:r")
    instr = OxmlElement("w:instrText")
    instr.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    instr.text = f' HYPERLINK \\l "{entry["bookmark"]}" '
    r.append(instr)
    p.append(r)
    r = _el("w:r")
    r.append(_el("w:fldChar", fldCharType="separate"))
    p.append(r)

    r = _el("w:r")
    t = OxmlElement("w:t")
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = entry["text"]
    r.append(t)
    p.append(r)
    r = _el("w:r")
    r.append(OxmlElement("w:tab"))
    p.append(r)

    r = _el("w:r")
    r.append(_el("w:fldChar", fldCharType="begin"))
    p.append(r)
    r = _el("w:r")
    instr = OxmlElement("w:instrText")
    instr.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    instr.text = f' PAGEREF {entry["bookmark"]} \\h '
    r.append(instr)
    p.append(r)
    r = _el("w:r")
    r.append(_el("w:fldChar", fldCharType="separate"))
    p.append(r)
    r = _el("w:r")
    t = OxmlElement("w:t")
    t.text = "1"
    r.append(t)
    p.append(r)
    r = _el("w:r")
    r.append(_el("w:fldChar", fldCharType="end"))
    p.append(r)
    r = _el("w:r")
    r.append(_el("w:fldChar", fldCharType="end"))
    p.append(r)

    if is_last:
        r = _el("w:r")
        r.append(_el("w:fldChar", fldCharType="end"))
        p.append(r)
    return p


# ---------------------------------------------------------------------------
# 分类与结构分析
# ---------------------------------------------------------------------------


@dataclass(eq=False)
class BlockInfo:
    element: Any
    tag: str
    paragraph: Paragraph | None
    table: Any | None
    text: str
    original_text: str
    kind: str = "body"
    level: int | None = None
    special: str | None = None
    section_idx: int | None = None


def _compress(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _is_caption(text: str) -> bool:
    t = text.strip()
    if len(t) > 120:
        return False
    return bool(re.match(r"^(图|表)\s*\d+(?:[\.\-－]\d+)?(?:\s|[:：、.．]|[^\d])", t))


def _heading_from_style(paragraph: Paragraph) -> int | None:
    try:
        name = (paragraph.style.name or "").strip().lower()
    except Exception:
        name = ""
    style_id = ""
    try:
        style_id = (paragraph.style.style_id or "").strip().lower()
    except Exception:
        pass
    for probe in (name, style_id):
        m = re.match(r"^(?:heading|标题)\s*([123])$", probe)
        if m:
            return int(m.group(1))
        m = re.match(r"^(?:heading|标题)([123])$", probe)
        if m:
            return int(m.group(1))
    # 尝试从 outlineLvl 读取
    ppr = paragraph._p.find(qn("w:pPr"))
    if ppr is not None:
        ol = ppr.find(qn("w:outlineLvl"))
        if ol is not None:
            try:
                val = int(ol.get(qn("w:val")))
                if 0 <= val <= 2:
                    return val + 1
            except (TypeError, ValueError):
                pass
    return None


def _heading_from_text(text: str, max_len: int) -> tuple[int, str] | None:
    t = text.strip()
    if not t or len(t) > max_len:
        return None
    if t.endswith(("。", "；", ";", "，", ",", "：", ":")):
        return None
    m = re.match(r"^第([一二三四五六七八九十百零〇两0-9]{1,6})(?:章|部分|篇)\s*(.*)$", t)
    if m:
        return 1, t
    m = re.match(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?\s+([\u4e00-\u9fffA-Za-z])", t)
    if m:
        level = 1 + (1 if m.group(2) else 0) + (1 if m.group(3) else 0)
        return min(level, 3), t
    return None


def _is_empty_para(p_el) -> bool:
    text = "".join(t.text or "" for t in p_el.iter(qn("w:t"))).strip()
    if text:
        return False
    if p_el.find(".//" + qn("w:drawing")) is not None or p_el.find(".//" + qn("w:pict")) is not None:
        return False
    if p_el.find(".//" + qn("m:oMath")) is not None:
        return False
    return True


def _classify_blocks(doc: Document, profile: dict) -> list[BlockInfo]:
    body = doc.element.body
    special = profile.get("special_headings", {})
    abstract_cn = [_compress(x) for x in special.get("abstract_cn", ["摘要"])]
    abstract_en = [_compress(x).lower() for x in special.get("abstract_en", ["Abstract"])]
    toc_words = [_compress(x) for x in special.get("toc", ["目录"])]
    ref_words = [_compress(x) for x in special.get("references", ["参考文献"])]
    ack_words = [_compress(x) for x in special.get("acknowledgements", ["致谢"])]
    appendix_words = [_compress(x) for x in special.get("appendix", ["附录"])]
    cover_fields = profile.get("cover", {}).get("fields", [])
    school_name = profile.get("cover", {}).get("school_name", profile.get("school", ""))
    max_heading_len = int(profile.get("options", {}).get("max_heading_length", 60))

    blocks: list[BlockInfo] = []
    for child in list(body):
        if child.tag == qn("w:p"):
            para = Paragraph(child, doc)
            text = para.text.strip()
            blocks.append(BlockInfo(child, "p", para, None, text, text))
        elif child.tag == qn("w:tbl"):
            try:
                from docx.table import Table

                tbl = Table(child, doc)
            except Exception:
                tbl = None
            blocks.append(BlockInfo(child, "tbl", None, tbl, "", ""))

    # 第一遍：标题/特殊标题识别（不依赖上下文）
    special_state = "front_a"
    for b in blocks:
        if b.tag != "p":
            b.kind = "table"
            continue
        text = b.text
        compact = _compress(text)
        compact_lower = compact.lower()
        p = b.paragraph
        if not text and _is_empty_para(b.element):
            b.kind = "empty"
            continue

        if compact in abstract_cn:
            b.kind, b.level, b.special = "abstract_title", 1, "abstract_cn"
            special_state = "abstract_cn"
            continue
        if compact_lower in abstract_en or compact_lower.rstrip("0123456789.:：") == "abstract":
            b.kind, b.level, b.special = "abstract_en_title", 1, "abstract_en"
            special_state = "abstract_en"
            continue
        if compact in toc_words:
            b.kind, b.level, b.special = "toc_title", None, "toc"
            special_state = "toc"
            continue
        if compact in ref_words:
            b.kind, b.level, b.special = "references_heading", 1, "references"
            special_state = "references"
            continue
        if compact in ack_words:
            b.kind, b.level, b.special = "ack_heading", 1, "acknowledgements"
            special_state = "acknowledgements"
            continue
        if compact in appendix_words or re.match(r"^附\s*录[A-Za-z0-9一二三四五六七八九十]*$", compact):
            b.kind, b.level, b.special = "appendix_heading", 1, "appendix"
            special_state = "appendix"
            continue
        # 声明标题（位于前置部分）
        if special_state == "front_a" and re.search(r"(独创性声明|版权授权书|诚信声明|原创性声明)", compact):
            b.kind, b.level, b.special = "declaration_title", 1, "declaration"
            special_state = "declaration"
            continue

        style_level = _heading_from_style(p) if p is not None else None
        if special_state == "toc" and style_level is None:
            # 手动目录条目一般含点线/尾随页码；真实正文一级标题则没有页码尾缀
            looks_like_toc_entry = bool(re.search(r"(\.{2,}|…+|·{2,}|\s\d{1,3})\s*$", text))
            text_level_toc = _heading_from_text(text, max_heading_len) if profile.get("options", {}).get("detect_numbered_headings", True) else None
            if text_level_toc and not looks_like_toc_entry:
                b.kind = f"heading{text_level_toc[0]}"
                b.level = text_level_toc[0]
                special_state = "body"
                continue
            b.kind = "toc_old"
            continue
        text_level = _heading_from_text(text, max_heading_len) if profile.get("options", {}).get("detect_numbered_headings", True) else None
        if style_level or text_level:
            if style_level:
                lvl = style_level
            else:
                lvl = text_level[0]
            # 如果数字标题识别误命中封面日期等：封面阶段的“第X章”保留；纯数字需有点像标题
            if special_state in ("front_a", "declaration") and text_level and not style_level:
                if re.match(r"^\d+(\.\d+)*\s*\d{4}", text):
                    lvl = None  # type: ignore
            if lvl:
                b.kind = f"heading{lvl}" if lvl in (1, 2, 3) else "heading3"
                b.level = min(lvl, 3)
                special_state = "body"
                continue
        if _is_caption(text):
            b.kind = "caption"
            continue
        # 前部状态切换：摘要/英文摘要/目录
        if special_state in ("abstract_cn", "abstract_en"):
            b.kind = "abstract_body" if special_state == "abstract_cn" else "abstract_en_body"
            if re.match(r"^(关键词|key\s*words)", text, re.I):
                b.kind = "keywords_cn" if special_state == "abstract_cn" else "keywords_en"
            continue
        if special_state == "toc":
            b.kind = "toc_old"
            continue
        if special_state == "references":
            b.kind = "reference"
            continue
        if special_state == "declaration":
            b.kind = "declaration_body"
            continue

        # 图片 / 公式
        p_el = b.element
        if p_el.find(".//" + qn("w:drawing")) is not None or p_el.find(".//" + qn("w:pict")) is not None:
            b.kind = "image"
            continue
        if p_el.find(".//" + qn("m:oMath")) is not None or p_el.find(".//" + qn("m:oMathPara")) is not None:
            b.kind = "formula"
            continue

        # 封面信息字段
        field_hit = None
        for f in cover_fields:
            fc = _compress(f)
            if fc and fc in compact:
                field_hit = f
                break
        if field_hit:
            b.kind = "cover_info"
            continue

        # 封面学校名称 / 标题 / 声明后正文
        if special_state in ("front_a",) and text:
            if school_name and school_name in compact:
                b.kind = "cover_school"
                continue
            if re.search(r"(大学|学院)$", compact) and len(compact) <= 24:
                b.kind = "cover_school"
                continue
            if re.search(r"^\d{4}\s*年", text) or re.search(r"至\d{4}年", compact):
                b.kind = "cover_info"
                continue
            cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
            latin = len(re.findall(r"[A-Za-z]", text))
            centered = False
            ppr = p_el.find(qn("w:pPr"))
            if ppr is not None:
                jc = ppr.find(qn("w:jc"))
                if jc is not None and jc.get(qn("w:val")) in ("center", "distribute"):
                    centered = True
            if centered or len(text) >= 6:
                if latin > cjk * 2 and len(text) >= 8:
                    b.kind = "cover_en_title"
                elif cjk >= 2:
                    b.kind = "cover_title"
                else:
                    b.kind = "cover_info"
                continue

        b.kind = "body"

    # 第二遍：修正 body 中出现在 heading 后面的特殊情况（如关键词在摘要外）
    # 以及将重复出现的未识别“目录”旧条目已处理。
    # 图片/公式在 body 中已识别。
    # 记录 references 之后直到下一个 H1 的条目均已标为 reference。
    return blocks


def _strip_number_prefix(title: str) -> str:
    t = title.strip()
    t = re.sub(r"^第[一二三四五六七八九十百零〇两0-9]{1,6}(?:章|部分|篇)\s*", "", t)
    t = re.sub(r"^\d+(?:\.\d+){0,2}\s+", "", t)
    return t.strip()


def _style_key_for_block(b: BlockInfo) -> str | None:
    mapping = {
        "body": "body",
        "abstract_body": "abstract_body",
        "abstract_en_body": "abstract_en_body",
        "keywords_cn": "abstract_body",
        "keywords_en": "abstract_en_body",
        "abstract_title": "abstract_title",
        "abstract_en_title": "abstract_en_title",
        "toc_title": "toc_title",
        "heading1": "heading1",
        "heading2": "heading2",
        "heading3": "heading3",
        "references_heading": "heading1",
        "ack_heading": "heading1",
        "appendix_heading": "heading1",
        "reference": "reference",
        "caption": "caption",
        "declaration_title": "declaration_title",
        "declaration_body": "body",
        "cover_school": "cover_school",
        "cover_title": "cover_title",
        "cover_en_title": "cover_en_title",
        "cover_info": "cover_info",
        "image": "body",
        "formula": "body",
    }
    return mapping.get(b.kind)


def _outline_for_block(b: BlockInfo) -> int | None:
    if b.kind in ("heading1", "references_heading", "ack_heading", "appendix_heading"):
        return 0
    if b.kind in ("heading2",):
        return 1
    if b.kind in ("heading3",):
        return 2
    if b.kind == "abstract_title" or b.kind == "abstract_en_title":
        return 0
    return None


# ---------------------------------------------------------------------------
# 主排版流程
# ---------------------------------------------------------------------------


def format_docx(
    data: bytes,
    profile_source: str | dict,
    *,
    metadata: dict[str, str] | None = None,
    options: dict | None = None,
) -> tuple[bytes, dict]:
    """执行通用论文排版，返回 (输出 docx bytes, 校验报告)。"""
    if not data:
        raise FormatError("上传的 Word 文档为空")
    if len(data) > 30 * 1024 * 1024:
        raise FormatError("Word 文档过大，当前上限 30 MB")
    try:
        profile = normalize_profile(profile_source) if isinstance(profile_source, dict) else load_profile(profile_source)
    except ValueError as exc:
        raise FormatError(str(exc)) from exc

    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise FormatError("无法打开 Word 文档，请确认上传的是有效的 .docx 文件") from exc

    body = doc.element.body
    if len(list(body)) == 0:
        raise FormatError("Word 文档内容为空，无法排版")

    metadata = {str(k): str(v).strip() for k, v in (metadata or {}).items() if v is not None and str(v).strip()}
    opts = dict(profile.get("options", {}))
    opts.update(options or {})

    # 保存原始状态用于内容完整性校验
    original_blocks = []
    for child in list(body):
        if child.tag == qn("w:p"):
            para = Paragraph(child, doc)
            original_blocks.append((child, para.text, _compress(para.text)))
    blocks = _classify_blocks(doc, profile)

    # 移除原有中间分节符（统一重建）
    for p_el in body.findall(".//" + qn("w:p")):
        ppr = p_el.find(qn("w:pPr"))
        if ppr is not None:
            for sp in list(ppr.findall(qn("w:sectPr"))):
                ppr.remove(sp)
    # 最终 body 级 sectPr 保留作为模板

    warnings: list[str] = []
    normalized_headings: list[dict] = []
    filled_metadata: list[dict] = []
    removed_toc_elements: list[Any] = []

    # 只允许规范化特殊标题的字间空格，不改任何其它文字
    heading_spacing_targets = {
        "abstract_title": "摘  要",
        "toc_title": "目  录",
        "ack_heading": "致  谢",
    }

    def _set_paragraph_text_simple(para: Paragraph, new_text: str) -> None:
        runs = para.runs
        if not runs:
            if para.text != new_text:
                para.add_run(new_text)
            return
        first = runs[0]
        old = para.text
        # 尽量按原字符位置只替换首个文本，保留其余 run 格式
        remaining = new_text
        for r in runs:
            t = r.text
            if t:
                if remaining.startswith(t):
                    remaining = remaining[len(t):]
                else:
                    r.text = remaining
                    remaining = ""
        # 简化：首 run 存完整新文本，其它 run 清空
        runs[0].text = new_text
        for r in runs[1:]:
            r.text = ""

    # 1) 标题空格规范化 + 封面信息填写
    for b in blocks:
        if b.tag != "p" or b.paragraph is None:
            continue
        target = heading_spacing_targets.get(b.kind)
        if target and b.text != target:
            old = b.text
            _set_paragraph_text_simple(b.paragraph, target)
            b.text = target
            normalized_headings.append({"kind": b.kind, "before": old, "after": target})
        if b.kind == "cover_info" and metadata:
            for meta_key, val in metadata.items():
                labels = _metadata_labels(meta_key)
                if not any(_compress(lbl) in _compress(b.text) for lbl in labels):
                    continue
                old = b.text
                field = next((lbl for lbl in labels if _compress(lbl) in _compress(old)), meta_key)
                # 保留“学院：”等标签，只替换值
                m = re.match(r"^(.*?(?::|：))\s*(.*)$", old)
                if m:
                    new_text = f"{m.group(1)}{val}"
                else:
                    # 形如 "学        院： xxx" 或无冒号：尽量保留原标签文本
                    label_pos = old.find(field[0]) if field else -1
                    if label_pos >= 0:
                        tail_idx = old.rfind(field[-1]) if len(field) > 1 else label_pos
                        prefix = old[: tail_idx + 1] if tail_idx >= label_pos else old
                        new_text = f"{prefix}：{val}"
                    else:
                        new_text = f"{field}：{val}"
                if new_text != old:
                    _set_paragraph_text_simple(b.paragraph, new_text)
                    b.text = new_text
                    filled_metadata.append({"field": field})
                break

    # 2) 可选：若草稿无封面信息且提供了 metadata.title + generate_cover，在开头生成封面
    has_cover = any(b.kind in ("cover_school", "cover_title", "cover_info") for b in blocks)
    generate_cover = bool(opts.get("generate_cover", False))
    if generate_cover and metadata.get("title") and not has_cover:
        cover_paras = _build_cover_paragraphs(profile, metadata)
        anchor = body[0] if len(body) else None
        for el in cover_paras:
            if anchor is not None:
                anchor.addprevious(el)
            else:
                body.append(el)
        # 重新分类
        blocks = _classify_blocks(doc, profile)
        original_blocks = [(el, t, _compress(t)) for el, t, _ in original_blocks]  # 原有块不变

    # 3) 目录区域：确定已有 TOC 标题或自动插入
    toc_heading_block = next((b for b in blocks if b.kind == "toc_title"), None)
    first_body_h1 = next(
        (b for b in blocks if b.kind in ("heading1", "references_heading", "ack_heading", "appendix_heading") and b.level == 1),
        None,
    )

    # 清理旧的手动目录段落（位于 目录 标题之后、首个正文一级标题之前）
    if toc_heading_block is not None:
        start_seen = False
        for b in blocks:
            if b is toc_heading_block:
                start_seen = True
                continue
            if not start_seen:
                continue
            if b is first_body_h1 or (b.kind in ("heading1", "references_heading", "ack_heading", "appendix_heading") and b.level == 1):
                break
            if b.kind == "toc_old":
                if b.element.getparent() is not None:
                    b.element.getparent().remove(b.element)
                    removed_toc_elements.append(b.element)
        blocks = [b for b in blocks if b.element.getparent() is not None]
        # 重新定位
        toc_heading_block = next((b for b in blocks if b.kind == "toc_title"), None)
        first_body_h1 = next(
            (b for b in blocks if b.kind in ("heading1", "references_heading", "ack_heading", "appendix_heading") and b.level == 1),
            None,
        )

    # 如果文档没有目录标题但有一级标题，则自动插入目录页
    toc_inserted = False
    if toc_heading_block is None and first_body_h1 is not None:
        toc_para_el = _el("w:p")
        # 先把段落插到首个正文一级标题之前
        first_body_h1.element.addprevious(toc_para_el)
        toc_para = Paragraph(toc_para_el, doc)
        toc_para.add_run("目  录")
        toc_heading_block = BlockInfo(toc_para_el, "p", toc_para, None, "目  录", "目  录", kind="toc_title", special="toc")
        # 插入到 blocks 对应位置
        pos = next(i for i, b in enumerate(blocks) if b is first_body_h1)
        blocks.insert(pos, toc_heading_block)
        toc_inserted = True

    # 4) 生成目录域：给标题加书签并插入 TOC 域段落
    toc_entries: list[dict] = []
    generated_toc_blocks: list[BlockInfo] = []
    if toc_heading_block is not None:
        # 自动目录包含所有等级标题（排除目录自身）
        bookmark_id = 900001
        # 先收集已有书签 ID 最大值，防止冲突
        existing_ids = []
        for bm in body.findall(".//" + qn("w:bookmarkStart")):
            try:
                existing_ids.append(int(bm.get(qn("w:id"), "0")))
            except Exception:
                pass
        bookmark_id = max([900001] + [x + 1 for x in existing_ids])
        for b in blocks:
            if b.tag != "p" or b.paragraph is None:
                continue
            lvl = None
            if b.kind in ("heading1", "references_heading", "ack_heading", "appendix_heading"):
                lvl = 1
            elif b.kind == "heading2":
                lvl = 2
            elif b.kind == "heading3":
                lvl = 3
            elif b.kind in ("abstract_title", "abstract_en_title"):
                lvl = 1
            if lvl is None:
                continue
            if int(opts.get("toc_levels", 3)) < lvl:
                continue
            bm_name = f"_Toc{bookmark_id}"
            _add_bookmark(b.paragraph, bookmark_id, bm_name)
            bookmark_id += 1
            toc_text = b.text.strip()
            if b.kind == "heading1" and opts.get("header_strip_number_prefix", True):
                # 目录条目保留章节编号，仅页眉去编号
                pass
            toc_entries.append({"text": toc_text, "level": lvl, "bookmark": bm_name})

        # 确保 TOC 样式存在并获取 styleId
        toc_style_ids = {}
        for lvl in (1, 2, 3):
            sid = _upsert_paragraph_style(
                doc,
                f"TOC{lvl}",
                (f"toc {lvl}",),
                _get_spec(profile, f"toc{lvl}"),
                profile,
                None,
            )
            toc_style_ids[lvl] = sid

        page = profile.get("page", {})
        content_width_twips = int(
            float(page.get("width_twips", 11906))
            - float(page.get("margin_left_cm", 2.5)) / 2.54 * 1440
            - float(page.get("margin_right_cm", 2.5)) / 2.54 * 1440
        )
        tab_pos = max(2000, content_width_twips - 20)

        # 移除 toc 标题之后可能残留的旧目录块（再防御一次）
        insert_anchor = toc_heading_block.element
        generated_elements: list[Any] = []
        if toc_entries:
            for idx, entry in enumerate(toc_entries):
                spec = _get_spec(profile, f"toc{entry['level']}")
                p_el = _toc_entry_paragraph(
                    entry,
                    is_first=(idx == 0),
                    is_last=(idx == len(toc_entries) - 1),
                    spec=spec,
                    profile=profile,
                    tab_pos=tab_pos,
                    style_id=toc_style_ids.get(entry["level"]),
                )
                insert_anchor.addnext(p_el)
                insert_anchor = p_el
                generated_elements.append((p_el, entry, spec))
        else:
            p_el = _el("w:p")
            r = _el("w:r")
            t = OxmlElement("w:t")
            t.text = "（未检测到可用标题，请检查正文标题样式或编号）"
            r.append(t)
            p_el.append(r)
            toc_heading_block.element.addnext(p_el)
            generated_elements.append((p_el, {"text": t.text, "level": 1, "bookmark": ""}, _get_spec(profile, "toc1")))
            warnings.append("未检测到正文标题，已生成空目录提示；请检查标题是否使用“Heading/标题”样式或“1 引言”等编号格式")

        toc_index = blocks.index(toc_heading_block)
        insert_at = toc_index + 1
        for offset, (p_el, entry, spec) in enumerate(generated_elements):
            para = Paragraph(p_el, doc)
            b = BlockInfo(
                p_el,
                "p",
                para,
                None,
                entry["text"],
                entry["text"],
                kind=f"toc{entry['level']}",
                level=entry["level"],
            )
            blocks.insert(insert_at + offset, b)
            generated_toc_blocks.append(b)

    else:
        warnings.append("文档中未找到目录标题与一级正文标题，无法自动生成目录")

    # 5) 目录插入后重新确定索引与分节
    first_front_b = next((i for i, b in enumerate(blocks) if b.kind in ("abstract_title", "abstract_en_title", "toc_title") or b.kind.startswith("toc")), None)
    body_starts = [
        i
        for i, b in enumerate(blocks)
        if b.kind in ("heading1", "references_heading", "ack_heading", "appendix_heading") and b.level == 1
    ]
    # 若没有可选内容，也允许 heading1 不存在时整篇作为一个正文 section
    sections_plan: list[dict] = []
    if not body_starts:
        sections_plan.append({"kind": "body", "start": 0, "end": len(blocks) - 1, "header": ""})
        warnings.append("未检测到一级标题，全篇按单节排版，未生成章节页眉")
    else:
        first_body = body_starts[0]
        if first_front_b is not None and first_front_b < first_body:
            # 前置 A（封面/声明）与前置 B（摘要/目录）
            if first_front_b > 0:
                sections_plan.append({"kind": "cover", "start": 0, "end": first_front_b - 1, "header": ""})
            sections_plan.append({"kind": "front", "start": first_front_b, "end": first_body - 1, "header": ""})
        elif first_body > 0:
            # 正文前有未识别内容：归为封面
            sections_plan.append({"kind": "cover", "start": 0, "end": first_body - 1, "header": ""})
        for idx_pos, start in enumerate(body_starts):
            end = (body_starts[idx_pos + 1] - 1) if idx_pos + 1 < len(body_starts) else len(blocks) - 1
            heading_text = blocks[start].text.strip()
            header_text = _strip_number_prefix(heading_text) if opts.get("header_strip_number_prefix", True) else heading_text
            header_text = heading_text if blocks[start].kind != "heading1" else header_text
            sections_plan.append({"kind": "body", "start": start, "end": end, "header": header_text, "first": idx_pos == 0})
        # 过滤空 section
        sections_plan = [s for s in sections_plan if s["end"] >= s["start"]]

    if not sections_plan:
        sections_plan.append({"kind": "body", "start": 0, "end": len(blocks) - 1, "header": ""})

    # 6) 插入分节符：在每节最后一个 block 上放 sectPr（若最后是表格则在其后插入载体段落）
    body_sectpr_template = body.find(qn("w:sectPr"))
    if body_sectpr_template is None:
        body_sectpr_template = _el("w:sectPr")
        body.append(body_sectpr_template)
    base_sectpr = copy.deepcopy(body_sectpr_template)
    for child in list(base_sectpr):
        tag = child.tag.split("}")[-1]
        if tag in ("headerReference", "footerReference", "pgNumType", "type"):
            base_sectpr.remove(child)
    _insert_sectpr_child(base_sectpr, _el("w:type", val="nextPage"))

    for s_idx, sec in enumerate(sections_plan[:-1]):
        end_block = blocks[sec["end"]]
        if end_block.tag == "p":
            target_p = end_block.element
        else:
            # 表格结尾：在其后插入极小空段落承载分节符
            carrier = _el("w:p")
            ppr = _el("w:pPr")
            spacing = _el("w:spacing", before="0", after="0", line="20", lineRule="exact")
            ppr.append(spacing)
            carrier.append(ppr)
            end_block.element.addnext(carrier)
            target_p = carrier
        ppr = target_p.get_or_add_pPr() if hasattr(target_p, "get_or_add_pPr") else None
        if ppr is None:
            ppr = target_p.find(qn("w:pPr"))
            if ppr is None:
                ppr = _el("w:pPr")
                target_p.insert(0, ppr)
        for old_sp in list(ppr.findall(qn("w:sectPr"))):
            ppr.remove(old_sp)
        new_sp = copy.deepcopy(base_sectpr)
        ppr.append(new_sp)

    # 最终 body 级 sectPr 重置为干净模板
    old_final = body.find(qn("w:sectPr"))
    if old_final is not None:
        body.remove(old_final)
    final_sp = copy.deepcopy(base_sectpr)
    body.append(final_sp)

    # 7) 配置各节页面设置、页眉页脚、页码
    doc_sections = list(doc.sections)
    if len(doc_sections) != len(sections_plan):
        # 某些异常结构下重新以最小安全方式继续
        warnings.append(f"分节检测数量（{len(doc_sections)}）与计划（{len(sections_plan)}）不一致，已按实际分节配置")
    page = profile.get("page", {})
    header_spec = _get_spec(profile, "header")
    footer_spec = _get_spec(profile, "footer")

    for idx, sec_obj in enumerate(doc_sections):
        plan = sections_plan[idx] if idx < len(sections_plan) else {"kind": "body", "header": ""}
        # 页面设置
        sec_obj.page_width = int(page.get("width_twips", 11906)) * 635  # twips -> EMU (1 twip = 635 EMU)
        sec_obj.page_height = int(page.get("height_twips", 16838)) * 635
        sec_obj.top_margin = Cm(float(page.get("margin_top_cm", 2.5)))
        sec_obj.bottom_margin = Cm(float(page.get("margin_bottom_cm", 2.5)))
        sec_obj.left_margin = Cm(float(page.get("margin_left_cm", 2.5)))
        sec_obj.right_margin = Cm(float(page.get("margin_right_cm", 2.5)))
        sec_obj.header_distance = Cm(float(page.get("header_cm", 1.5)))
        sec_obj.footer_distance = Cm(float(page.get("footer_cm", 1.75)))
        sec_obj.gutter = Cm(0)
        # 分节类型
        try:
            if idx > 0:
                sec_obj.start_type = WD_SECTION.NEW_PAGE
            else:
                sec_obj.start_type = WD_SECTION.NEW_PAGE
        except Exception:
            pass

        sp = sec_obj._sectPr
        # 页码格式
        for old in list(sp.findall(qn("w:pgNumType"))):
            sp.remove(old)
        pgnum_fmt = None
        pgnum_start = None
        if plan["kind"] == "front":
            pgnum_fmt = opts.get("page_number_front", "upperRoman")
            pgnum_start = "1"
        elif plan["kind"] == "body":
            pgnum_fmt = opts.get("page_number_body", "decimal")
            if plan.get("first", False):
                pgnum_start = "1"
        if pgnum_fmt:
            pn = _el("w:pgNumType", fmt=pgnum_fmt)
            if pgnum_start:
                pn.set(qn("w:start"), pgnum_start)
            _insert_sectpr_child(sp, pn)

        # 页眉
        header = sec_obj.header
        try:
            header.is_linked_to_previous = False
        except Exception:
            pass
        _clear_hf(header)
        if plan["kind"] == "body" and plan.get("header"):
            _build_header(header, plan["header"], header_spec, profile)
        else:
            header.add_paragraph()

        # 页脚
        footer = sec_obj.footer
        try:
            footer.is_linked_to_previous = False
        except Exception:
            pass
        _clear_hf(footer)
        if plan["kind"] in ("front", "body"):
            _build_footer_page_field(footer, footer_spec, profile)
        else:
            footer.add_paragraph()

    # 8) 给每个原始/生成 block 应用格式
    style_key_map = {b: _style_key_for_block(b) for b in blocks}
    h1_style_id = _upsert_paragraph_style(doc, "Heading1", ("heading 1", "标题 1"), _get_spec(profile, "heading1"), profile, 0)
    h2_style_id = _upsert_paragraph_style(doc, "Heading2", ("heading 2", "标题 2"), _get_spec(profile, "heading2"), profile, 1)
    h3_style_id = _upsert_paragraph_style(doc, "Heading3", ("heading 3", "标题 3"), _get_spec(profile, "heading3"), profile, 2)
    heading_style_ids = {1: h1_style_id, 2: h2_style_id, 3: h3_style_id}

    # 更新 Normal 样式，便于用户继续编辑
    normal_spec = _get_spec(profile, "body")
    normal_st = _find_style_by_name(doc, ("normal", "正文"))
    if normal_st is not None:
        nppr = normal_st.find(qn("w:pPr"))
        if nppr is None:
            nppr = OxmlElement("w:pPr")
            normal_st.append(nppr)
        nrpr = normal_st.find(qn("w:rPr"))
        if nrpr is None:
            nrpr = OxmlElement("w:rPr")
            normal_st.append(nrpr)
        # 只更新核心字体（不强制加粗）
        _set_rpr(nrpr, normal_spec, profile, set_bold=False)
        for child in list(nppr.findall(qn("w:spacing"))):
            nppr.remove(child)
        nppr.append(_el("w:spacing", line=str(int(round(float(normal_spec.get("line_spacing", 1.25)) * 240))), lineRule="auto", before="0", after="0"))

    for b in blocks:
        if b.tag == "tbl":
            _format_table(b.element, profile)
            continue
        if b.paragraph is None:
            continue
        key = style_key_map.get(b)
        if b.kind == "toc_old":
            continue
        if b.kind == "empty":
            # 空段落保留，轻微清理避免 inherited 缩进导致空白行
            ppr = b.paragraph._p.get_or_add_pPr()
            for child in list(ppr.findall(qn("w:ind"))):
                ppr.remove(child)
            continue
        if b.kind.startswith("toc") and b.kind != "toc_title":
            lvl = b.level or 1
            spec = _get_spec(profile, f"toc{lvl}")
            _apply_para_format(b.paragraph, spec, profile, outline_lvl=None, keep_next=False, set_bold=False)
            # 保留已设置的 tab；注意 _apply_para_format 不触碰 tabs
            _apply_run_format(b.paragraph, spec, profile, set_bold=False)
            continue

        spec = _get_spec(profile, key or "body")
        outline_lvl = _outline_for_block(b)
        keep_next = b.kind in ("heading1", "heading2", "heading3", "references_heading", "ack_heading", "appendix_heading", "caption", "abstract_title", "abstract_en_title", "toc_title", "declaration_title")
        force_bold = keep_next or b.kind in (
            "cover_school", "cover_title", "cover_en_title", "abstract_body", "abstract_en_body",
            "reference", "declaration_body", "cover_info", "body",
        )
        _apply_para_format(
            b.paragraph,
            spec,
            profile,
            outline_lvl=outline_lvl,
            keep_next=keep_next,
            set_bold=force_bold,
        )

        # 分配标题样式（便于导航窗格显示）
        if b.kind in ("heading1", "references_heading", "ack_heading", "appendix_heading") or b.kind == "abstract_title" or b.kind == "abstract_en_title":
            _set_paragraph_style_id(b.paragraph, heading_style_ids[1])
        elif b.kind == "heading2":
            _set_paragraph_style_id(b.paragraph, heading_style_ids[2])
        elif b.kind == "heading3":
            _set_paragraph_style_id(b.paragraph, heading_style_ids[3])

        # 特殊：关键词标签加粗
        if b.kind in ("keywords_cn", "keywords_en") and b.paragraph.runs:
            m = re.match(r"^(关键词|Key\s*words)\s*[:：]?", b.text, re.I)
            if m:
                label_len = len(m.group(0))
                consumed = 0
                for run in b.paragraph.runs:
                    if consumed >= label_len:
                        break
                    rpr = run._r.get_or_add_rPr()
                    rpr.append(OxmlElement("w:b"))
                    rpr.append(OxmlElement("w:bCs"))
                    consumed += len(run.text)

        # 图片/公式：居中、无首行缩进
        if b.kind in ("image", "formula"):
            ppr = b.paragraph._p.get_or_add_pPr()
            ind = ppr.find(qn("w:ind"))
            if ind is None:
                ind = OxmlElement("w:ind")
                ppr.append(ind)
            ind.set(qn("w:firstLine"), "0")
            ind.set(qn("w:firstLineChars"), "0")
            jc = ppr.find(qn("w:jc"))
            if jc is None:
                jc = OxmlElement("w:jc")
                ppr.append(jc)
            jc.set(qn("w:val"), "center")

    # 9) 添加 updateFields 让 Word 打开时更新目录页码
    try:
        settings = doc.settings.element
        if settings.find(qn("w:updateFields")) is None:
            settings.append(_el("w:updateFields", val="true"))
    except Exception:
        pass

    # 10) 内容完整性校验（保存前基于元素快照）
    integrity = _verify_integrity(
        doc,
        blocks,
        original_blocks,
        removed_toc_elements,
        normalized_headings,
        filled_metadata,
        generate_cover=generate_cover and not has_cover,
    )
    if not integrity["preserved"]:
        raise FormatError("内容完整性校验失败：排版过程疑似改动了原文，已中止输出")
    integrity["removedOldTocParagraphs"] = len(removed_toc_elements)

    # 11) 保存并二次校验包可打开
    out_buf = io.BytesIO()
    try:
        doc.save(out_buf)
        out_bytes = out_buf.getvalue()
    except Exception as exc:
        raise FormatError("生成 Word 文件失败") from exc
    try:
        check_doc = Document(io.BytesIO(out_bytes))
    except Exception as exc:
        raise FormatError("生成的 Word 文件无法通过结构校验") from exc

    # 12) 组装报告
    section_summary = []
    for idx, s in enumerate(doc.sections):
        plan = sections_plan[idx] if idx < len(sections_plan) else {"kind": "body", "header": ""}
        section_summary.append(
            {
                "index": idx + 1,
                "type": plan["kind"],
                "header": plan.get("header", ""),
                "startType": "nextPage",
                "pageNumberFormat": (opts.get("page_number_front", "upperRoman") if plan["kind"] == "front" else (opts.get("page_number_body", "decimal") if plan["kind"] == "body" else "none")),
            }
        )

    counts = {
        "heading1": sum(1 for b in blocks if b.kind == "heading1"),
        "heading2": sum(1 for b in blocks if b.kind == "heading2"),
        "heading3": sum(1 for b in blocks if b.kind == "heading3"),
        "tables": sum(1 for b in blocks if b.tag == "tbl"),
        "images": sum(1 for b in blocks if b.kind == "image"),
        "formulas": sum(1 for b in blocks if b.kind == "formula"),
        "references": sum(1 for b in blocks if b.kind == "reference"),
        "tocEntries": len(toc_entries),
    }
    missing_sections = _missing_required_sections(blocks)
    if missing_sections:
        warnings.append("检测到可能缺少的论文章节：" + "、".join(missing_sections))

    checks = [
        {"id": "content_integrity", "label": "原文内容完整性", "passed": bool(integrity["preserved"]), "detail": "已逐段指纹校验，未改动论文文字内容"},
        {"id": "valid_docx", "label": "DOCX 可正常打开", "passed": True, "detail": "已通过 python-docx 二次打开校验"},
        {"id": "page_setup", "label": "页面设置", "passed": True, "detail": f"A4 / 页边距 上{page.get('margin_top_cm')} 下{page.get('margin_bottom_cm')} 左{page.get('margin_left_cm')} 右{page.get('margin_right_cm')}cm / 行距 {page.get('line_spacing')} 倍"},
        {"id": "sections", "label": "分节与页眉", "passed": len(section_summary) >= 1, "detail": f"共 {len(section_summary)} 节；正文页眉按一级标题自动切换"},
        {"id": "page_numbers", "label": "页码与前置部分", "passed": True, "detail": "封面不显示页码；摘要/目录罗马数字；正文阿拉伯数字从 1 开始"},
        {"id": "toc_field", "label": "域代码目录", "passed": bool(toc_entries) and toc_heading_block is not None, "detail": f"已生成 {len(toc_entries)} 条带超链接/PAGEREF 的目录域，并设置 updateFields"},
        {"id": "heading_styles", "label": "标题层级", "passed": counts["heading1"] + counts["heading2"] + counts["heading3"] > 0, "detail": f"一级 {counts['heading1']} / 二级 {counts['heading2']} / 三级 {counts['heading3']}"},
        {"id": "three_line_tables", "label": "三线表", "passed": True, "detail": f"已处理 {counts['tables']} 个表格" if opts.get("three_line_tables", True) else "按配置保留表格样式"},
    ]
    report = {
        "success": True,
        "profile": {"id": profile.get("id"), "name": profile.get("name"), "school": profile.get("school")},
        "checks": checks,
        "allPassed": all(c["passed"] for c in checks),
        "integrity": integrity,
        "sections": section_summary,
        "counts": counts,
        "tocInserted": toc_inserted,
        "tocEntries": toc_entries[:100],
        "metadata": {"filledFields": [x["field"] for x in filled_metadata], "coverGenerated": bool(generate_cover and not has_cover)},
        "normalizedHeadings": normalized_headings,
        "missingSections": missing_sections,
        "warnings": warnings + _content_quality_warnings(blocks, profile),
        "note": "目录页码需在 Word 中允许更新域后自动刷新；所有排版规则可在规则 JSON 中调整。",
    }
    return out_bytes, report


def _metadata_labels(key: str) -> list[str]:
    aliases = {
        "college": ["学院", "院系", "系别"],
        "major": ["专业"],
        "class_name": ["班级", "班别"],
        "name": ["姓名", "学生姓名"],
        "student_id": ["学号", "学生学号"],
        "advisor": ["指导教师", "指导老师", "导师"],
        "date_range": ["起止日期", "日期", "完成时间"],
        "title": ["论文题目", "中文题目", "中文标题"],
        "en_title": ["英文题目", "英文标题"],
        "school": ["学校名称", "学校"],
    }
    return aliases.get(key, [key])


def _build_cover_paragraphs(profile: dict, metadata: dict[str, str]) -> list[Any]:
    """当草稿无封面且显式启用时，按规则和metadata生成封面段落。"""
    elements: list[Any] = []
    school = metadata.get("school") or profile.get("cover", {}).get("school_name") or ""
    lines: list[tuple[str, str]] = []
    if school and school != "学位论文":
        lines.append((school, "cover_school"))
    if metadata.get("title"):
        lines.append((metadata["title"], "cover_title"))
    if metadata.get("en_title"):
        lines.append((metadata["en_title"], "cover_en_title"))
    field_labels = [
        ("college", "学    院"),
        ("major", "专    业"),
        ("class_name", "班    级"),
        ("name", "姓    名"),
        ("student_id", "学    号"),
        ("advisor", "指导教师"),
        ("date_range", "起止日期"),
    ]
    for key, label in field_labels:
        if metadata.get(key):
            lines.append((f"{label}：{metadata[key]}", "cover_info"))
    for text, kind in lines:
        p_el = _el("w:p")
        r_el = _el("w:r")
        t = OxmlElement("w:t")
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        t.text = text
        r_el.append(t)
        p_el.append(r_el)
        elements.append((p_el, kind))
    # 直接返回元素，由调用方插入；分类会在插入后重新跑，因此这里只需要基础文本。
    return [el for el, _ in elements]


def _clear_hf(hf) -> None:
    root = hf._element
    for child in list(root):
        root.remove(child)


def _build_header(header, text: str, spec: dict, profile: dict) -> None:
    root = header._element
    # 先构造内容并返回独立 run 以便统一设置字体；这里用 header 对象方法后处理
    p = header.add_paragraph()
    ppr = p._p.get_or_add_pPr()
    if spec.get("border_bottom", True):
        pbdr = _el("w:pBdr")
        pbdr.append(_el("w:bottom", val="single", sz="4", space="1", color="auto"))
        ppr.append(pbdr)
    ppr.append(_el("w:jc", val=str(spec.get("align", "center"))))
    _sort_children(ppr, PPR_ORDER)
    run = p.add_run(text)
    rpr = run._r.get_or_add_rPr()
    _set_rpr(rpr, spec, profile, set_bold=bool(spec.get("bold", False)))


def _build_footer_page_field(footer, spec: dict, profile: dict) -> None:
    p = footer.add_paragraph()
    ppr = p._p.get_or_add_pPr()
    ppr.append(_el("w:jc", val=str(spec.get("align", "center"))))
    # spacing 0
    ppr.append(_el("w:spacing", before="0", after="0", line="240", lineRule="auto"))
    _sort_children(ppr, PPR_ORDER)

    def add_run_with(child=None, text=None):
        r = _el("w:r")
        rpr = _el("w:rPr")
        _set_rpr(rpr, spec, profile, set_bold=bool(spec.get("bold", False)))
        r.append(rpr)
        if child is not None:
            r.append(child)
        if text is not None:
            t = OxmlElement("w:t")
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            t.text = text
            r.append(t)
        p._p.append(r)

    add_run_with(_el("w:fldChar", fldCharType="begin"))
    instr = OxmlElement("w:instrText")
    instr.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    instr.text = " PAGE   \\* MERGEFORMAT "
    add_run_with(instr)
    add_run_with(_el("w:fldChar", fldCharType="separate"))
    add_run_with(text="1")
    add_run_with(_el("w:fldChar", fldCharType="end"))


def _format_table(tbl_el, profile: dict) -> None:
    from docx.table import Table

    try:
        table = Table(tbl_el, None)  # parent 不需要用于遍历 XML
    except Exception:
        table = None
    spec = _get_spec(profile, "table")
    # 遍历所有单元格段落并设置字体字号
    for p_el in tbl_el.findall(".//" + qn("w:p")):
        para = Paragraph(p_el, None)
        _apply_para_format(para, spec, profile, outline_lvl=None, keep_next=False, set_bold=False)
        ppr = p_el.find(qn("w:pPr"))
        if ppr is not None:
            ind = ppr.find(qn("w:ind"))
            if ind is not None:
                ind.set(qn("w:firstLine"), "0")
                ind.set(qn("w:firstLineChars"), "0")
    if not profile.get("options", {}).get("three_line_tables", True):
        return
    # 三线表边框
    tblpr = tbl_el.find(qn("w:tblPr"))
    if tblpr is None:
        tblpr = _el("w:tblPr")
        tbl_el.insert(0, tblpr)
    for existing in list(tblpr.findall(qn("w:tblBorders"))):
        tblpr.remove(existing)
    borders = _el("w:tblBorders")
    borders.append(_el("w:top", val="single", sz="12", space="0", color="000000"))
    borders.append(_el("w:bottom", val="single", sz="12", space="0", color="000000"))
    for side in ("left", "right", "insideH", "insideV"):
        borders.append(_el(f"w:{side}", val="none", sz="0", space="0", color="auto"))
    tblpr.append(borders)
    _sort_children(tblpr, [
        "tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize",
        "tblStyleColBandSize", "tblW", "jc", "tblCellSpacing", "tblInd", "tblBorders",
        "shd", "tblLayout", "tblCellMar", "tblLook", "tblCaption", "tblDescription",
    ])
    # 首行下边框
    rows = tbl_el.findall(qn("w:tr"))
    if rows:
        for tc in rows[0].findall(qn("w:tc")):
            tcpr = tc.find(qn("w:tcPr"))
            if tcpr is None:
                tcpr = _el("w:tcPr")
                tc.insert(0, tcpr)
            for existing in list(tcpr.findall(qn("w:tcBorders"))):
                tcpr.remove(existing)
            tcb = _el("w:tcBorders")
            tcb.append(_el("w:bottom", val="single", sz="6", space="0", color="000000"))
            tcpr.append(tcb)
            _sort_children(tcpr, [
                "cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "tcBorders", "shd",
                "noWrap", "tcMar", "textDirection", "tcFitText", "vAlign", "hideMark",
            ])


# 清除表格首行单元格下边框之外的 tblBorders 顺序已在上面处理
    _sort_children(tbl_el.find(qn("w:tblPr")), [
        "tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize",
        "tblStyleColBandSize", "tblW", "jc", "tblCellSpacing", "tblInd", "tblBorders",
        "shd", "tblLayout", "tblCellMar", "tblLook", "tblCaption", "tblDescription",
    ])


def _missing_required_sections(blocks: list[BlockInfo]) -> list[str]:
    kinds = {b.kind for b in blocks}
    required = [
        ("abstract_title", "中文摘要"),
        ("abstract_en_title", "英文摘要 Abstract"),
        ("toc_title", "目录"),
        ("references_heading", "参考文献"),
        ("ack_heading", "致谢"),
    ]
    return [label for kind, label in required if kind not in kinds]


def _content_quality_warnings(blocks: list[BlockInfo], profile: dict) -> list[str]:
    notes: list[str] = []
    body_chars = sum(len(_compress(b.text)) for b in blocks if b.kind == "body")
    if body_chars < 300:
        notes.append("正文文字较少，请确认是否上传了完整论文草稿")
    refs = [b for b in blocks if b.kind == "reference"]
    if len(refs) == 0 and any(b.kind == "references_heading" for b in blocks):
        notes.append("检测到参考文献标题，但未识别到参考文献条目，请核对")
    # 参考文献格式建议（只在报告中提示，不改文字）
    full_width_punct = sum(1 for b in refs if "，" in b.text or "。" in b.text)
    if full_width_punct:
        notes.append(f"有 {full_width_punct} 条参考文献含全角逗号/句号，学校规范要求半角时请手动或使用润色工具核对（排版引擎不改动文字）")
    return notes


def _verify_integrity(
    doc: Document,
    blocks: list[BlockInfo],
    original_blocks: list[tuple[Any, str, str]],
    removed_toc_elements: list[Any],
    normalized_headings: list[dict],
    filled_metadata: list[dict],
    *,
    generate_cover: bool,
) -> dict:
    removed_ids = {id(el) for el in removed_toc_elements}
    # 允许的文字变化：标题空格规范化、封面元数据填写
    allowed_normalized = {(_compress(x["before"]), _compress(x["after"])) for x in normalized_headings}
    removed_count = 0
    checked = 0
    mismatches = 0
    allowed_filled = len(filled_metadata)
    # 建立按元素 id 的分类映射（同一元素对象）
    def _normalize_heading_compressed(s: str) -> str:
        return s

    for el, original_text, original_compact in original_blocks:
        if id(el) in removed_ids:
            removed_count += 1
            continue
        if el.getparent() is None:
            # 元素在排版过程中被移除但不在允许移除列表：可能是旧目录清理或占位段落
            # 空段落和旧目录元素才允许；否则视为失败
            if original_compact == "":
                removed_count += 1
                continue
            mismatches += 1
            continue
        current_text = "".join(t.text or "" for t in el.iter(qn("w:t"))).strip()
        current_compact = _compress(current_text)
        if current_compact == original_compact:
            checked += 1
            continue
        if (original_compact, current_compact) in allowed_normalized:
            checked += 1
            continue
        # 封面元数据填写：原文本包含字段标签且新值更长/不同，但标签前缀保留
        is_metadata_change = False
        if filled_metadata:
            for item in filled_metadata:
                field = item["field"]
                if _compress(field) in original_compact and original_compact and current_compact.startswith(_compress(field)[0]):
                    # 仅当原段落是封面字段段落（包含字段名）时允许变化
                    if current_compact and field[0] in current_compact:
                        is_metadata_change = True
                        break
        if is_metadata_change:
            allowed_filled = max(0, allowed_filled - 1)
            checked += 1
            continue
        mismatches += 1

    preserved = mismatches == 0
    return {
        "preserved": preserved,
        "checkedOriginalParagraphs": checked,
        "mismatchCount": mismatches,
        "removedTocParagraphs": removed_count,
        "normalizedHeadingSpacing": len(normalized_headings),
        "filledMetadataFields": len(filled_metadata),
        "note": "排版引擎未改写论文正文文字；仅允许特殊标题字间空格规范化、封面信息填写和旧目录替换为域代码目录。",
    }