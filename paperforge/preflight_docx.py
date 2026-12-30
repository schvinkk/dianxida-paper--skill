"""论文体检 Word 报告（可编辑 .docx）。

纯 python-docx 生成，采用“纸上书房”暖纸 / 松墨绿 / 赭石配色，
适合学生存档、打印修改和教师批注；不依赖任何外部模板或字体文件。
"""
from __future__ import annotations

import io
from datetime import datetime
from typing import Any

from .docx_style import (
    PALETTE, _cell_margins, _no_borders, _set_run_font, _shade,
    add_bullet, add_callout, add_cover, add_paragraph, add_table, new_document,
)

_SEV_LABEL = {"high": "优先处理", "medium": "建议处理", "low": "可选优化"}
_SEV_TONE = {"high": "red", "medium": "amber", "low": "paper"}
_SEV_FILL = {"high": PALETTE["red_soft"], "medium": PALETTE["amber_soft"], "low": "FAF8F2"}


def _fmt_time(value: str) -> str:
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return str(value or "—")


def _score_tone(score: float) -> tuple[str, str]:
    if score >= 85:
        return PALETTE["green"], PALETTE["green_soft"]
    if score >= 70:
        return PALETTE["ochre"], PALETTE["ochre_soft"]
    if score >= 55:
        return "B54708", PALETTE["amber_soft"]
    return PALETTE["red"], PALETTE["red_soft"]


def _add_score_box(doc, report: dict[str, Any]) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt

    score = float(report.get("score") or 0)
    color, soft = _score_tone(score)
    table = doc.add_table(rows=1, cols=2)
    table.autofit = False
    _no_borders(table)
    left, right = table.rows[0].cells
    left.width = Cm(4.9)
    right.width = Cm(11.7)
    _shade(left, soft)
    _shade(right, PALETTE["surface"])
    _cell_margins(left, top=170, bottom=170, left=160, right=160)
    _cell_margins(right, top=170, bottom=170, left=220, right=220)

    lp = left.paragraphs[0]
    lp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    lp.paragraph_format.space_after = Pt(0)
    r = lp.add_run(f"{int(round(score))}")
    _set_run_font(r, east="微软雅黑", ascii_font="Calibri", size=36, bold=True, color=color)
    lp2 = left.add_paragraph()
    lp2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    lp2.paragraph_format.space_after = Pt(0)
    r2 = lp2.add_run("综合得分 / 100")
    _set_run_font(r2, east="微软雅黑", ascii_font="Calibri", size=8.5, color=PALETTE["muted"])

    rp = right.paragraphs[0]
    rp.paragraph_format.space_after = Pt(3)
    r3 = rp.add_run(str(report.get("grade") or "—"))
    _set_run_font(r3, east="微软雅黑", ascii_font="Calibri", size=17, bold=True, color=color)
    rp2 = right.add_paragraph()
    rp2.paragraph_format.space_after = Pt(0)
    rp2.paragraph_format.line_spacing = 1.45
    r4 = rp2.add_run(str(report.get("summary") or ""))
    _set_run_font(r4, east="宋体", ascii_font="Calibri", size=9.5, color=PALETTE["ink"])
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(2)


def render_preflight_docx(report: dict[str, Any]) -> bytes:
    """把 preflight 报告 JSON 渲染成可编辑的 Word 体检报告。"""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    doc = new_document(footer_label="论文体检报告")
    f = report.get("file") or {}
    st = report.get("structure") or {}
    ci = report.get("citations") or {}
    wr = report.get("writing") or {}
    co = report.get("compliance") or {}

    add_cover(
        doc,
        kicker="PaperForge 论文工坊 · 免费论文体检",
        title="论文体检报告",
        meta_lines=[
            f"文件：{f.get('name') or '—'}（{f.get('format') or '—'} · 约 {f.get('wordCount') or 0} 字 · {f.get('paragraphCount') or 0} 段）",
            f"生成时间：{_fmt_time(report.get('generatedAt') or '')}　·　引擎版本：{report.get('engineVersion') or '—'}",
        ],
    )
    _add_score_box(doc, report)

    # 一、维度得分
    doc.add_heading("一、维度得分", level=1)
    add_table(
        doc,
        ["维度", "得分", "满分", "说明"],
        [[d.get("label"), f"{float(d.get('score') or 0):g}", d.get("max"), d.get("summary")] for d in report.get("dimensions", [])],
        widths=[3.0, 1.5, 1.4, 10.7], align_right_cols=(1, 2), first_col_bold=True,
    )

    # 二、优先修改清单
    actions = report.get("actions") or []
    doc.add_heading("二、优先修改清单", level=1)
    if actions:
        add_paragraph(doc, "按影响程度排序，建议从上往下逐条处理；完成后重新体检，对比分数与问题变化。", size=9.5, color=PALETTE["muted"])
        rows = []
        fills = []
        for a in actions:
            sev = str(a.get("severity") or "low")
            rows.append([
                str(a.get("priority") or ""),
                _SEV_LABEL.get(sev, sev),
                str(a.get("title") or ""),
                str(a.get("detail") or ""),
            ])
            fills.append(_SEV_FILL.get(sev, "FAF8F2"))
        add_table(doc, ["优先级", "级别", "问题", "修改建议"], rows,
                  widths=[1.3, 1.9, 3.9, 9.5], align_right_cols=(0,), first_col_bold=True, row_fills=fills)
    else:
        add_paragraph(doc, "未发现明显问题。")

    # 三、论文结构
    doc.add_heading("三、论文结构", level=1)
    add_paragraph(
        doc,
        f"识别到 {st.get('presentCount', 0)}/{st.get('expectedCount', 0)} 个常见章节，共 {st.get('headingCount', 0)} 个章节标题"
        f"（其中 {st.get('numberedHeadingCount', 0)} 个带章节编号）。",
    )
    abs_info = st.get("abstract") or {}
    kw_info = st.get("keywords") or {}
    if abs_info.get("found"):
        if abs_info.get("isEnglish"):
            abs_line = f"英文摘要约 {abs_info.get('words', 0)} 词"
        else:
            abs_line = f"中文摘要约 {abs_info.get('chars', 0)} 字"
            abs_line += "；英文摘要已配套" if abs_info.get("englishPresent") else "；未识别到英文摘要"
        add_bullet(doc, abs_line, bold_prefix="摘要：")
    if kw_info.get("found"):
        items = "；".join(kw_info.get("items") or [])
        add_bullet(doc, f"{kw_info.get('count', 0)} 个" + (f"（{items}）" if items else ""), bold_prefix="关键词：")
    for it in st.get("issues") or []:
        add_bullet(doc, str(it.get("message") or ""), bold_prefix=f"[{_SEV_LABEL.get(it.get('severity'), it.get('severity'))}] ")

    sections = st.get("sections") or []
    sec_rows = []
    for sec in sections:
        state = "已识别" if sec.get("found") else ("未识别" if sec.get("required") else "未识别（可选）")
        detail = f"{sec.get('heading') or '—'}（约 {sec.get('chars') or 0} 字）" if sec.get("found") else "—"
        sec_rows.append([
            sec.get("label") or "",
            "必需" if sec.get("required") else "建议",
            state,
            detail,
        ])
    if sec_rows:
        add_table(doc, ["章节", "要求", "状态", "识别标题 / 篇幅"], sec_rows,
                  widths=[3.0, 1.4, 2.2, 10.0], first_col_bold=True)

    outline = st.get("outline") or []
    if outline:
        doc.add_heading("章节大纲（前 20 条）", level=3)
        ol_rows = []
        for h in outline[:20]:
            ol_rows.append(["  " * (max(1, min(int(h.get("level") or 1), 4)) - 1) + f"L{h.get('level', 1)}", h.get("title") or "", f"{h.get('wordCount') or 0} 字"])
        add_table(doc, ["层级", "标题", "估算字数"], ol_rows, widths=[1.4, 12.6, 2.6], align_right_cols=(2,), font_size=9)

    # 四、引用与参考文献
    doc.add_heading("四、引用与参考文献", level=1)
    add_table(
        doc,
        ["指标", "数值", "指标", "数值"],
        [
            ["参考文献条目", ci.get("referenceCount", 0), "正文引用标注", ci.get("inTextCitationCount", 0)],
            ["含类型标识", f"{ci.get('withTypeMarker', 0)}/{ci.get('referenceCount', 0)}", "含出版年份", f"{ci.get('withYear', 0)}/{ci.get('referenceCount', 0)}"],
            ["编号引用", ci.get("numberedCitationCount", 0), "作者-年份引用", ci.get("authorYearCitationCount", 0)],
            ["疑似重复文献", ci.get("duplicateReferenceCount", 0), "文献编号跳号", len(ci.get("referenceNumberGaps") or [])],
        ],
        widths=[3.4, 4.2, 3.6, 4.4], first_col_bold=True,
    )
    if ci.get("missingReferences"):
        add_paragraph(doc, "正文引用但文献表缺失：" + "、".join(f"[{n}]" for n in ci["missingReferences"][:30]), size=9.5, color=PALETTE["red"])
    if ci.get("unusedReferences"):
        add_paragraph(doc, "文献表列出但疑似未引用：" + "、".join(f"[{n}]" for n in ci["unusedReferences"][:30]), size=9.5, color=PALETTE["amber"])
    for it in ci.get("issues") or []:
        sev = it.get("severity") or "low"
        add_bullet(
            doc,
            str(it.get("message") or "") + (f"（示例：{it.get('sample')}）" if it.get("sample") else ""),
            bold_prefix=f"[{_SEV_LABEL.get(sev, sev)}] ",
        )
    previews = ci.get("unusedPreviews") or []
    if previews:
        doc.add_heading("疑似未引用文献预览", level=3)
        for item in previews[:8]:
            add_bullet(doc, f"[{item.get('number')}] {item.get('text')}", size=9)
    entries = ci.get("entriesPreview") or []
    if entries:
        doc.add_heading("参考文献条目预览（前 8 条）", level=3)
        for idx, entry in enumerate(entries, start=1):
            add_bullet(doc, str(entry), bold_prefix=f"{idx}. ", size=9)
    add_callout(
        doc, "引用整理建议",
        "可使用 PaperForge「参考文献工坊」粘贴或上传论文，自动统一 GB/T 7714 常见格式、补全文献类型标识、检查重复与漏引，并导出可编辑的 Word 文献表。",
        tone="green",
    )

    # 五、行文规范
    doc.add_heading("五、行文规范", level=1)
    highlights = wr.get("highlights") or []
    if highlights:
        flat = []
        for h in highlights[:4]:
            flat.extend([str(h.get("label") or ""), str(h.get("value") or "")])
        rows_hl = [flat[i:i + 4] for i in range(0, len(flat), 4)]
        for r_hl in rows_hl:
            while len(r_hl) < 4:
                r_hl.append("")
        add_table(doc, ["指标", "数值", "指标", "数值"], rows_hl, widths=[3.4, 4.9, 3.4, 4.9], first_col_bold=True)
    style_hits = wr.get("styleHits") or []
    if style_hits:
        doc.add_heading("表达提示", level=3)
        add_table(
            doc,
            ["类别", "命中次数", "关键词", "示例"],
            [[h.get("label"), h.get("count"), "、".join(h.get("keywords") or []), " / ".join(h.get("samples") or [])] for h in style_hits],
            widths=[2.2, 1.6, 4.2, 8.6], align_right_cols=(1,), first_col_bold=True,
        )
    for it in wr.get("issues") or []:
        sev = it.get("severity") or "low"
        add_bullet(
            doc,
            str(it.get("message") or "") + (f"（示例：{it.get('sample')}）" if it.get("sample") else ""),
            bold_prefix=f"[{_SEV_LABEL.get(sev, sev)}] ",
        )

    # 六、学术规范
    doc.add_heading("六、学术规范", level=1)
    check_rows = [["✓ 通过" if c.get("passed") else "⚠ 待检查", c.get("label") or "", c.get("detail") or ""] for c in co.get("checks", [])]
    if check_rows:
        add_table(doc, ["结果", "检查项", "说明"], check_rows, widths=[2.0, 4.5, 10.1], first_col_bold=True)
    ft = co.get("figuresTables") or {}
    if ft.get("captions"):
        doc.add_heading("识别到的图表标题", level=3)
        cap_rows = []
        mentioned = ft.get("mentioned") or {}
        for c in ft.get("captions", [])[:30]:
            kind = c.get("kind")
            num = str(c.get("number") or "")
            cited = num in (mentioned.get(kind) or [])
            cap_rows.append([f"{c.get('label') or ''}{num}", c.get("text") or "", "正文已引用" if cited else "正文未引用"])
        add_table(doc, ["编号", "标题", "正文引用"], cap_rows, widths=[1.8, 11.2, 3.6], font_size=9)

    # 七、修改路线
    doc.add_heading("七、下一步修改路线", level=1)
    steps = [
        "先按「优先修改清单」处理高优先级问题：缺失章节、引用不对应、占位内容与图表编号。",
        "整理参考文献：使用「参考文献工坊」统一 GB/T 7714 常见格式并核对未引用 / 重复条目。",
        "按学校规则统一版式：使用「学校规则排版」检查字体字号、标题层级、页眉页脚与目录。",
        "改完后重新做一次免费论文体检，对比分数与问题清单变化；需要时再做四维检测与辅助改写。",
    ]
    for idx, step in enumerate(steps, start=1):
        add_paragraph(doc, f"{idx}. {step}", size=9.8, space_after=3)

    add_callout(doc, "使用边界", str(report.get("disclaimer") or "论文体检为免费启发式预检，不替代学校审查或正式查重结论，所有结果需人工复核。"), tone="paper")
    add_paragraph(doc, "本报告由 PaperForge 论文工坊自动生成，可直接在 Word / WPS 中编辑、批注或重新排版。", size=8.5, color=PALETTE["muted"], italic=True)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
