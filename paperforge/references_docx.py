"""参考文献规范化结果的 Word 文档（可编辑 .docx）。"""
from __future__ import annotations

import io
from datetime import datetime
from typing import Any

from .docx_style import (
    PALETTE, _set_run_font, add_callout, add_cover, add_paragraph, add_table, new_document,
)

_SEV_LABEL = {"high": "优先核对", "medium": "建议核对", "low": "可选优化"}


def _fmt_time(value: str) -> str:
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return str(value or "—")


def render_references_docx(report: dict[str, Any]) -> bytes:
    doc = new_document(footer_label="参考文献规范化清单")
    stats = report.get("stats") or {}
    entries = report.get("entries") or []

    add_cover(
        doc,
        kicker="PaperForge 论文工坊 · 参考文献工坊",
        title="参考文献规范化清单",
        meta_lines=[
            f"共 {stats.get('total', 0)} 条文献 · 已规范化 {stats.get('normalizedCount', 0)} 条 · 疑似重复 {stats.get('duplicateCount', 0)} 条",
            f"生成时间：{_fmt_time(report.get('generatedAt') or '')}　·　引擎版本：{report.get('engineVersion') or '—'}",
        ],
    )

    doc.add_heading("一、检查概览", level=1)
    add_table(
        doc,
        ["指标", "数量", "说明"],
        [
            ["识别文献总数", stats.get("total", 0), "按行或 [n] 编号识别的文献条目"],
            ["已规范化", stats.get("normalizedCount", 0), "按 GB/T 7714 常见形式重排作者、题名、类型标识与出处"],
            ["自动补全类型标识", stats.get("typeInferredCount", 0), "依题名/出处关键词推测 [J]/[M]/[D]/[C]/[EB/OL] 等，请核对"],
            ["疑似重复文献", stats.get("duplicateCount", 0), "题名+年份或 DOI 相同的条目"],
            ["缺少年份 / 出处", f"{stats.get('missingYearCount', 0)} / {stats.get('missingSourceCount', 0)}", "缺少出版年份 / 刊名、出版社、学位单位或网址"],
        ],
        widths=[4.6, 2.6, 9.4], first_col_bold=True,
    )

    issues = report.get("issues") or []
    if issues:
        doc.add_heading("二、需要优先核对的问题", level=1)
        add_table(
            doc,
            ["级别", "问题说明", "示例"],
            [[_SEV_LABEL.get(i.get("severity"), i.get("severity")), i.get("message") or "", i.get("sample") or "—"] for i in issues],
            widths=[1.9, 8.2, 6.5],
        )

    doc.add_heading("三、规范化后的参考文献（可直接复制到论文）", level=1)
    add_paragraph(
        doc,
        "以下条目已按出现顺序重新编号并整理为 GB/T 7714 常见形式。Word 中可直接修改；如学校要求“顺序编码制”，请同步调整正文 [n] 引用编号。",
        size=9.5, color=PALETTE["muted"],
    )
    if entries:
        for e in entries:
            p = doc.add_paragraph()
            pf = p.paragraph_format
            pf.left_indent = None
            from docx.shared import Cm, Pt
            pf.left_indent = Cm(0.78)
            pf.first_line_indent = Cm(-0.78)
            pf.space_after = Pt(6)
            pf.line_spacing = 1.5
            r = p.add_run(f"[{e.get('number')}] {e.get('normalized')}")
            _set_run_font(r, east="宋体", ascii_font="Calibri", size=10.5, color=PALETTE["ink"])
            if e.get("duplicateOf"):
                tag = p.add_run(f"　（疑似与第 {e['duplicateOf']} 条重复）")
                _set_run_font(tag, east="微软雅黑", ascii_font="Calibri", size=8.5, color=PALETTE["red"])
    else:
        add_paragraph(doc, "没有识别到有效的参考文献条目。请确认上传文件包含“参考文献”章节，或每行粘贴一条文献。")

    flagged = [e for e in entries if e.get("issues")]
    if flagged:
        doc.add_heading("四、逐条核对提示", level=1)
        rows = []
        for e in flagged[:80]:
            msgs = "；".join(i.get("message") or "" for i in e.get("issues", []))
            rows.append([f"[{e.get('number')}]", e.get("typeMarker") or "—", "待核对", f"{e.get('title') or e.get('raw') or ''}"[:80], msgs])
        add_table(
            doc, ["序号", "类型", "状态", "条目题名（节选）", "提示"],
            rows, widths=[1.2, 1.5, 1.5, 5.0, 7.4], font_size=8.8,
        )

    doc.add_heading("五、使用建议", level=1)
    for idx, step in enumerate([
        "先核对自动补全的文献类型标识（如 [J] 期刊、[M] 图书、[D] 学位论文、[C] 会议论文、[EB/OL] 电子资源）。",
        "对照原文检查作者姓名、题名、刊名、年份、卷期页码是否完整；本工具不会联网核验文献真实性。",
        "正文引用编号必须与文献表一一对应；可回到「论文体检」免费检查漏引、未引用与编号顺序问题。",
        "按学校规范确认作者数量缩写、标点体例和字号行距后，再定稿提交。",
    ], start=1):
        add_paragraph(doc, f"{idx}. {step}", size=9.8, space_after=3)

    add_callout(doc, "使用边界", str(report.get("disclaimer") or "参考文献整理为规则辅助结果，请结合学校规范与原始文献人工核对。"), tone="paper")
    add_paragraph(doc, "本清单由 PaperForge 论文工坊自动生成，可直接在 Word / WPS 中编辑、批注或另存为 PDF。", size=8.5, color=PALETTE["muted"], italic=True)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
