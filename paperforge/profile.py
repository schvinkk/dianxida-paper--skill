"""学校论文格式规则：内置配置加载、自定义 JSON 校验、从学校要求 Word 自动提取规则。"""
from __future__ import annotations

import copy
import io
import json
import re
from pathlib import Path

from docx import Document

PROFILE_DIR = Path(__file__).resolve().parent / "data" / "profiles"
BUILTIN_IDS = ("dxat", "generic")

SIZE_NAME_TO_PT = {
    "初号": 42.0,
    "小初": 36.0,
    "一号": 26.0,
    "小一": 24.0,
    "二号": 22.0,
    "小二": 18.0,
    "三号": 16.0,
    "小三": 15.0,
    "四号": 14.0,
    "小四": 12.0,
    "五号": 10.5,
    "小五": 9.0,
    "六号": 7.5,
}
KNOWN_FONTS = ["方正小标宋_GBK", "Times New Roman", "宋体", "黑体", "楷体", "仿宋_GB2312", "仿宋", "微软雅黑", "华文中宋", "Arial"]
CJK_FONTS = ["方正小标宋_GBK", "宋体", "黑体", "楷体", "仿宋_GB2312", "仿宋", "微软雅黑", "华文中宋"]

_STYLE_TARGETS = [
    ("heading1", "heading1", r"(?:一级标题|1级标题|章标题|一级题名)"),
    ("heading2", "heading2", r"(?:二级标题|2级标题|节标题|二级题名)"),
    ("heading3", "heading3", r"(?:三级标题|3级标题|三级题名)"),
    ("body", "body", r"(?:正文(?:文字|内容)?(?:要求|格式|排版)?)(?!.*(?:标题|参考文献|摘要))"),
    ("abstract_body", "abstract_body", r"(?:摘要正文|中文摘要内容)"),
    ("abstract_title", "abstract_title", r"(?:摘要标题|中文摘要标题)"),
    ("abstract_en_title", "abstract_en_title", r"(?:abstract\s*标题|英文摘要标题)"),
    ("toc_title", "toc_title", r"(?:目录标题)"),
    ("reference", "reference", r"(?:参考文献(?:正文|条目|内容|格式))"),
    ("header", "header", r"(?:页眉)"),
    ("footer", "footer", r"(?:页脚|页码)"),
    ("caption", "caption", r"(?:图题|表题|图表标题|图序和图题|表序和表题)"),
    ("table", "table", r"(?:表格内容|表内文字|表格文字)"),
    ("cover_title", "cover_title", r"(?:中文标题|论文题目|论文标题)"),
    ("cover_en_title", "cover_en_title", r"(?:英文标题|英文题目)"),
]


def deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def get_builtin_profile(profile_id: str = "generic") -> dict:
    if profile_id not in BUILTIN_IDS:
        raise ValueError(f"未知内置规则：{profile_id}")
    generic = _read_json(PROFILE_DIR / "generic.json")
    if profile_id == "generic":
        return generic
    override = _read_json(PROFILE_DIR / f"{profile_id}.json")
    return deep_merge(generic, override)


def list_builtin_profiles() -> list[dict]:
    out = []
    for pid in BUILTIN_IDS:
        p = get_builtin_profile(pid)
        out.append(
            {
                "id": p["id"],
                "name": p["name"],
                "school": p.get("school", ""),
                "version": p.get("version", "1.0"),
                "description": p.get("description", ""),
                "builtin": True,
            }
        )
    return out


def normalize_profile(profile: dict) -> dict:
    """校验并合并到通用默认配置，保证自定义规则缺失字段时仍可排版。"""
    if not isinstance(profile, dict):
        raise ValueError("格式规则必须为 JSON 对象")
    base = get_builtin_profile("generic")
    merged = deep_merge(base, profile)
    merged.setdefault("id", "custom")
    merged.setdefault("name", "自定义学校论文规范")
    merged.setdefault("school", "")
    merged.setdefault("version", "1.0")
    # 基本校验
    page = merged.get("page", {})
    for key in ("margin_top_cm", "margin_bottom_cm", "margin_left_cm", "margin_right_cm"):
        val = float(page.get(key, 2.5))
        if not (0.5 <= val <= 6.0):
            raise ValueError(f"页边距 {key} 超出合理范围（0.5–6.0cm）")
        page[key] = val
    spacing = float(page.get("line_spacing", 1.25))
    if not (0.8 <= spacing <= 4.0):
        raise ValueError("行距倍数超出合理范围（0.8–4.0）")
    page["line_spacing"] = spacing
    for key in ("width_twips", "height_twips"):
        val = int(page.get(key, 11906 if key == "width_twips" else 16838))
        if not (4000 <= val <= 40000):
            raise ValueError("页面尺寸超出合理范围")
        page[key] = val
    merged["page"] = page
    styles = merged.get("styles", {})
    for name, style in styles.items():
        if not isinstance(style, dict):
            raise ValueError(f"样式 {name} 配置格式错误")
        size = float(style.get("size_pt", 12))
        if not (5 <= size <= 72):
            raise ValueError(f"样式 {name} 字号超出合理范围（5–72pt）")
        style["size_pt"] = size
        if "first_line_chars" in style:
            fl = float(style.get("first_line_chars", 0))
            if not (0 <= fl <= 10):
                raise ValueError(f"样式 {name} 缩进超出合理范围")
            style["first_line_chars"] = fl
    merged["styles"] = styles
    return merged


def load_profile(source: str | Path | dict, *, allow_builtin: bool = True) -> dict:
    """支持内置 id、JSON 文件路径或 dict。"""
    if isinstance(source, dict):
        return normalize_profile(source)
    raw = str(source)
    if allow_builtin and raw in BUILTIN_IDS:
        return get_builtin_profile(raw)
    path = Path(raw)
    if not path.exists():
        raise ValueError(f"找不到格式规则文件：{raw}")
    try:
        data = _read_json(path)
    except json.JSONDecodeError as exc:
        raise ValueError("格式规则 JSON 解析失败") from exc
    return normalize_profile(data)


def _extract_requirement_text(data: bytes) -> list[str]:
    if not data or len(data) > 15 * 1024 * 1024:
        raise ValueError("学校要求文档为空或过大（上限 15MB）")
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise ValueError("无法打开学校要求文档，请上传 .docx 文件") from exc
    chunks: list[str] = []
    for p in doc.paragraphs:
        t = p.text.strip()
        if t:
            chunks.append(t)
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                chunks.append(" | ".join(cells))
    return chunks


def _find_font(segment: str) -> str | None:
    """优先匹配中文字体，避免“中文宋体+英文 Times New Roman”句式误把中文字体判成英文字体。"""
    lower = segment.lower()
    for font in CJK_FONTS + [f for f in KNOWN_FONTS if f not in CJK_FONTS]:
        if font.lower() in lower:
            return font
    return None


def _find_size_pt(segment: str) -> float | None:
    for name, pt in SIZE_NAME_TO_PT.items():
        if name in segment:
            return pt
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:pt|磅)", segment, re.I)
    if m:
        val = float(m.group(1))
        if 5 <= val <= 72:
            return val
    return None


def _apply_style_text(style: dict, segment: str, evidence: list[dict], style_name: str) -> bool:
    changed = False
    font = _find_font(segment)
    if font:
        style["font"] = font
        changed = True
        if "times" in font.lower():
            style["latin"] = "Times New Roman"
    if "times new roman" in segment.lower():
        style["latin"] = "Times New Roman"
        changed = True
    size = _find_size_pt(segment)
    if size:
        style["size_pt"] = size
        changed = True
    if "居中" in segment:
        style["align"] = "center"
        changed = True
    elif "两端对齐" in segment:
        style["align"] = "both"
        changed = True
    elif "右对齐" in segment:
        style["align"] = "right"
        changed = True
    elif "左对齐" in segment:
        style["align"] = "left"
        changed = True
    if "加粗" in segment or "粗体" in segment or "bold" in segment.lower():
        style["bold"] = True
        changed = True
    elif "不加粗" in segment:
        style["bold"] = False
        changed = True
    m = re.search(r"首行缩进\s*(?:约)?\s*(\d+(?:\.\d+)?)\s*(?:个)?字符", segment)
    if m:
        style["first_line_chars"] = float(m.group(1))
        changed = True
    elif "顶格" in segment or "无缩进" in segment or "不缩进" in segment:
        style["first_line_chars"] = 0
        changed = True
    m = re.search(r"(?:多倍行距|行距|行间距)\s*(?:为|：|:)?\s*(\d+(?:\.\d+)?)\s*倍", segment)
    if m:
        style["line_spacing"] = float(m.group(1))
        changed = True
    m = re.search(r"段前\s*(\d+(?:\.\d+)?)\s*磅", segment)
    if m:
        style["space_before_pt"] = float(m.group(1))
        changed = True
    m = re.search(r"段后\s*(\d+(?:\.\d+)?)\s*磅", segment)
    if m:
        style["space_after_pt"] = float(m.group(1))
        changed = True
    if changed:
        evidence.append({"target": style_name, "rule": segment[:110]})
    return changed


def parse_requirements_docx(data: bytes) -> dict:
    """从学校格式要求 Word 中启发式解析规则。

    返回可直接用于排版的 profile（基于通用规范合并）+ 解析证据，方便人工复核。
    不追求 100% 自动理解自然语言；未识别到的项保留通用默认值并给出提醒。
    """
    chunks = _extract_requirement_text(data)
    full_text = "\n".join(chunks)
    profile = copy.deepcopy(get_builtin_profile("generic"))
    profile.update(
        {
            "id": "custom",
            "name": "自定义学校论文规范",
            "school": "",
            "description": "由学校格式要求 Word 自动解析生成，请核对解析证据后使用。",
            "rules": [],
        }
    )
    evidence: list[dict] = []
    warnings: list[str] = []

    # 学校名称
    m = re.search(r"([\u4e00-\u9fff]{2,18}(?:大学|学院|学校))", full_text)
    if m:
        profile["school"] = m.group(1)
        profile["name"] = f"{m.group(1)}毕业论文规范"
        profile["cover"]["school_name"] = m.group(1)

    # 页面设置
    page = profile["page"]
    if "A4" in full_text.upper():
        page["width_twips"] = 11906
        page["height_twips"] = 16838
        evidence.append({"target": "page.size", "rule": "A4 幅面"})
    margin_patterns = {
        "margin_top_cm": r"(?:上(?:边距)?|页边距上)\s*(?:为|：|:)?\s*(\d+(?:\.\d+)?)\s*(?:cm|厘米)",
        "margin_bottom_cm": r"(?:下(?:边距)?|页边距下)\s*(?:为|：|:)?\s*(\d+(?:\.\d+)?)\s*(?:cm|厘米)",
        "margin_left_cm": r"(?:左(?:边距)?|页边距左)\s*(?:为|：|:)?\s*(\d+(?:\.\d+)?)\s*(?:cm|厘米)",
        "margin_right_cm": r"(?:右(?:边距)?|页边距右)\s*(?:为|：|:)?\s*(\d+(?:\.\d+)?)\s*(?:cm|厘米)",
    }
    for key, pat in margin_patterns.items():
        mm = re.search(pat, full_text)
        if mm:
            page[key] = float(mm.group(1))
            evidence.append({"target": f"page.{key}", "rule": mm.group(0)[:100]})
    mm = re.search(r"上下(?:边距)?\s*(?:为|：|:)?\s*(\d+(?:\.\d+)?)\s*(?:cm|厘米)", full_text)
    if mm:
        val = float(mm.group(1))
        if not any(e["target"] == "page.margin_top_cm" for e in evidence):
            page["margin_top_cm"] = val
        if not any(e["target"] == "page.margin_bottom_cm" for e in evidence):
            page["margin_bottom_cm"] = val
        evidence.append({"target": "page.margin_top_bottom_cm", "rule": mm.group(0)[:100]})
    mm = re.search(r"(?:行距|行间距)[^。；\n]{0,20}?(\d+(?:\.\d+)?)\s*倍", full_text)
    if mm:
        page["line_spacing"] = float(mm.group(1))
        evidence.append({"target": "page.line_spacing", "rule": mm.group(0)[:100]})
    if "双面" in full_text:
        page["duplex"] = True
        evidence.append({"target": "page.duplex", "rule": "双面印刷"})

    # 字体默认值
    body_font = _find_font("\n".join(c for c in chunks if "正文" in c) or full_text)
    if body_font:
        profile["fonts"]["body_east"] = body_font
    heading_font = _find_font("\n".join(c for c in chunks if "标题" in c) or full_text)
    if heading_font and heading_font != "Times New Roman":
        profile["fonts"]["heading_east"] = heading_font

    # 风格规则：按分句/条目匹配
    segments = re.split(r"(?<=[。；;])|\n", full_text)
    segments = [s.strip() for s in segments if s.strip()]
    for style_key, target_key, keyword_re in _STYLE_TARGETS:
        style = profile["styles"].setdefault(style_key, {})
        for seg in segments:
            if len(seg) > 260:
                seg = seg[:260]
            if re.search(keyword_re, seg, re.I):
                if _apply_style_text(style, seg, evidence, target_key):
                    break

    # 特定规则：摘要/目录/致谢标题字间空两格、页眉从正文开始、三线表
    if re.search(r"三线表", full_text):
        profile["options"]["three_line_tables"] = True
        evidence.append({"target": "options.three_line_tables", "rule": "三线表"})
    if re.search(r"页眉[^。\n]{0,40}(?:一级标题|章标题)", full_text):
        profile["options"]["header_strip_number_prefix"] = True
        evidence.append({"target": "options.header", "rule": "页眉使用当前一级标题"})
    if re.search(r"罗马数字", full_text):
        profile["options"]["page_number_front"] = "upperRoman"
        evidence.append({"target": "options.page_number_front", "rule": "前置部分罗马数字页码"})

    # 封面字段
    fields_found = []
    for field in ("学院", "专业", "班级", "姓名", "学号", "指导教师", "起止日期", "日期"):
        if field in full_text:
            fields_found.append(field)
    if fields_found:
        profile["cover"]["fields"] = fields_found
        evidence.append({"target": "cover.fields", "rule": "、".join(fields_found)})

    # 提取规则原文（最多 19 条）
    rule_lines = [re.sub(r"\s+", " ", s).strip()[:140] for s in segments if re.search(r"要求|格式|字体|字号|页边距|行距|页眉|页码", s)]
    profile["rules"] = rule_lines[:19]
    if len(evidence) < 3:
        warnings.append("自动识别到的规则较少，建议在自定义规则 JSON 中人工补充后再用于正式排版")
    try:
        profile = normalize_profile(profile)
    except ValueError as exc:
        warnings.append(f"解析结果存在超出范围的数值，已回退通用默认：{exc}")
        profile = normalize_profile({**profile, "page": get_builtin_profile("generic")["page"]})
    return {
        "profile": profile,
        "evidence": evidence[:80],
        "parsedCount": len(evidence),
        "segmentCount": len(chunks),
        "warnings": warnings,
        "note": "自动解析基于规则文本的启发式提取，请在排版前核对“解析证据”与规则 JSON。",
    }