"""纸上书房风格的 Word 文档样式工具（零外部模板，纯 python-docx）。

供“论文体检报告”和“参考文献工坊”共用，保证导出的 .docx 可编辑、可打印，
并保持与 Web 工作台一致的暖纸 / 松墨绿 / 赭石视觉语言。
"""
from __future__ import annotations

from typing import Any, Iterable, Sequence

PALETTE = {
    "green": "23564F",
    "green_soft": "E7EFEC",
    "ochre": "C0643B",
    "ochre_soft": "F7EBE2",
    "ink": "22302D",
    "muted": "65736F",
    "paper": "F4F1E8",
    "surface": "FFFDF8",
    "line": "DAD5C7",
    "red": "B42318",
    "red_soft": "FDECEA",
    "amber": "9A5B13",
    "amber_soft": "FDF3E1",
    "white": "FFFFFF",
}


def _set_run_font(run, *, east: str = "宋体", ascii_font: str = "Calibri", size: float | None = None,
                  bold: bool | None = None, color: str | None = None, italic: bool | None = None) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    run.font.name = ascii_font
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:ascii"), ascii_font)
    rfonts.set(qn("w:hAnsi"), ascii_font)
    rfonts.set(qn("w:eastAsia"), east)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if italic is not None:
        run.font.italic = italic
    if color:
        run.font.color.rgb = RGBColor.from_string(color)


def set_style_font(style, *, east: str = "宋体", ascii_font: str = "Calibri", size: float | None = None,
                   bold: bool | None = None, color: str | None = None) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    style.font.name = ascii_font
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:ascii"), ascii_font)
    rfonts.set(qn("w:hAnsi"), ascii_font)
    rfonts.set(qn("w:eastAsia"), east)
    if size is not None:
        style.font.size = Pt(size)
    if bold is not None:
        style.font.bold = bold
    if color:
        style.font.color.rgb = RGBColor.from_string(color)


def _shade(cell, hex_color: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tc_pr = cell._tc.get_or_add_tcPr()
    shd = tc_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tc_pr.append(shd)
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)


def _cell_margins(cell, top: int = 90, bottom: int = 90, left: int = 130, right: int = 130) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tc_pr = cell._tc.get_or_add_tcPr()
    mar = tc_pr.find(qn("w:tcMar"))
    if mar is None:
        mar = OxmlElement("w:tcMar")
        tc_pr.append(mar)
    for side, val in (("top", top), ("bottom", bottom), ("start", left), ("end", right), ("left", left), ("right", right)):
        el = mar.find(qn(f"w:{side}"))
        if el is None:
            el = OxmlElement(f"w:{side}")
            mar.append(el)
        el.set(qn("w:w"), str(val))
        el.set(qn("w:type"), "dxa")


def _table_borders(table, color: str = "DAD5C7", size: int = 4) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tbl_pr = table._tbl.tblPr
    borders = tbl_pr.find(qn("w:tblBorders"))
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        tbl_pr.append(borders)
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = borders.find(qn(f"w:{side}"))
        if el is None:
            el = OxmlElement(f"w:{side}")
            borders.append(el)
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(size))
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), color)


def _no_borders(table) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tbl_pr = table._tbl.tblPr
    borders = tbl_pr.find(qn("w:tblBorders"))
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        tbl_pr.append(borders)
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"), "nil")
        borders.append(el)


def add_field(paragraph, instr: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    run = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr_el = OxmlElement("w:instrText")
    instr_el.set(qn("xml:space"), "preserve")
    instr_el.text = f" {instr} "
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr_el)
    run._r.append(fld_end)


def new_document(*, footer_label: str, margins_cm: tuple[float, float, float, float] = (2.0, 2.0, 2.2, 2.2)):
    """创建 A4 文档，设置纸上书房字体、标题层级、页脚与页码。"""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(margins_cm[0])
    section.bottom_margin = Cm(margins_cm[1])
    section.left_margin = Cm(margins_cm[2])
    section.right_margin = Cm(margins_cm[3])

    for style_name in ("Normal", "Heading 1", "Heading 2", "Heading 3", "List Bullet", "Caption"):
        try:
            st = doc.styles[style_name]
        except KeyError:
            continue
        if style_name == "Normal":
            set_style_font(st, east="宋体", ascii_font="Calibri", size=10.5, color=PALETTE["ink"])
        elif style_name == "Heading 1":
            set_style_font(st, east="微软雅黑", ascii_font="Calibri", size=15, bold=True, color=PALETTE["green"])
        elif style_name == "Heading 2":
            set_style_font(st, east="微软雅黑", ascii_font="Calibri", size=12.5, bold=True, color=PALETTE["green"])
        elif style_name == "Heading 3":
            set_style_font(st, east="微软雅黑", ascii_font="Calibri", size=11, bold=True, color=PALETTE["ink"])
        else:
            set_style_font(st, size=10.5, color=PALETTE["ink"])
    pf = doc.styles["Normal"].paragraph_format
    pf.line_spacing = 1.45
    pf.space_after = Pt(5)
    for name, before, after in (("Heading 1", 16, 7), ("Heading 2", 12, 5), ("Heading 3", 9, 4)):
        try:
            hf = doc.styles[name].paragraph_format
            hf.space_before = Pt(before)
            hf.space_after = Pt(after)
            hf.keep_with_next = True
        except KeyError:
            pass

    footer = section.footer
    fp = footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fr = fp.add_run(f"PaperForge 论文工坊 · {footer_label}　第 ")
    _set_run_font(fr, east="微软雅黑", ascii_font="Calibri", size=8, color=PALETTE["muted"])
    add_field(fp, "PAGE")
    fr2 = fp.add_run(" 页 / 共 ")
    _set_run_font(fr2, east="微软雅黑", ascii_font="Calibri", size=8, color=PALETTE["muted"])
    add_field(fp, "NUMPAGES")
    fr3 = fp.add_run(" 页")
    _set_run_font(fr3, east="微软雅黑", ascii_font="Calibri", size=8, color=PALETTE["muted"])
    return doc


def add_cover(doc, *, kicker: str, title: str, meta_lines: Sequence[str], accent: str = "ochre") -> None:
    """封面式标题区：小引题 + 大标题 + 元信息 + 细分隔线。"""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(6)
    r = p.add_run(f"——  {kicker}  ——")
    _set_run_font(r, east="微软雅黑", ascii_font="Calibri", size=9.5, bold=True, color=PALETTE[accent])

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(8)
    r = p.add_run(title)
    _set_run_font(r, east="微软雅黑", ascii_font="Calibri", size=24, bold=True, color=PALETTE["ink"])

    for line in meta_lines:
        mp = doc.add_paragraph()
        mp.paragraph_format.space_after = Pt(2)
        mr = mp.add_run(line)
        _set_run_font(mr, east="微软雅黑", ascii_font="Calibri", size=9.5, color=PALETTE["muted"])


def add_table(doc, headers: Sequence[str], rows: Iterable[Sequence[Any]], *,
              widths: Sequence[float] | None = None, first_col_bold: bool = False,
              align_right_cols: Sequence[int] = (), font_size: float = 9.5,
              row_fills: Sequence[str] | None = None) -> Any:
    """带松墨绿表头的纸张风格表格；列宽单位为厘米。"""
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt

    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    row_list = [list(r) for r in rows]
    table = doc.add_table(rows=1, cols=len(headers))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    _table_borders(table)
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    table._tbl.tblPr.append(layout)
    hdr = table.rows[0].cells
    for i, text in enumerate(headers):
        hdr[i].text = ""
        _shade(hdr[i], PALETTE["green"])
        _cell_margins(hdr[i], top=95, bottom=95)
        para = hdr[i].paragraphs[0]
        para.paragraph_format.space_after = Pt(0)
        run = para.add_run(str(text))
        _set_run_font(run, east="微软雅黑", ascii_font="Calibri", size=font_size, bold=True, color=PALETTE["white"])
        if i in align_right_cols:
            para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    # 表头行重复
    tr_pr = table.rows[0]._tr.get_or_add_trPr()
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    tr_pr.append(tbl_header)

    for ridx, row in enumerate(row_list):
        cells = table.add_row().cells
        fill = None
        if row_fills and ridx < len(row_fills):
            fill = row_fills[ridx]
        elif ridx % 2 == 1:
            fill = "FAF8F2"
        for cidx, val in enumerate(row):
            cell = cells[cidx]
            cell.text = ""
            if fill:
                _shade(cell, fill)
            _cell_margins(cell, top=75, bottom=75)
            para = cell.paragraphs[0]
            para.paragraph_format.space_after = Pt(0)
            para.paragraph_format.line_spacing = 1.3
            run = para.add_run(str(val if val is not None else ""))
            _set_run_font(run, east="微软雅黑" if cidx == 0 and first_col_bold else "宋体",
                          ascii_font="Calibri", size=font_size,
                          bold=(first_col_bold and cidx == 0), color=PALETTE["ink"])
            if cidx in align_right_cols:
                para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    if widths:
        for idx, w in enumerate(widths):
            if idx < len(table.columns):
                table.columns[idx].width = Cm(w)
        for row in table.rows:
            for idx, w in enumerate(widths):
                if idx < len(row.cells):
                    row.cells[idx].width = Cm(w)
    # 表后留白
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(2)
    return table


def add_callout(doc, title: str, body: str, *, tone: str = "paper") -> None:
    """提示框（1×1 表格，浅纸底 + 左侧色条）。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    fill = {"paper": PALETTE["paper"], "green": PALETTE["green_soft"], "ochre": PALETTE["ochre_soft"],
            "red": PALETTE["red_soft"], "amber": PALETTE["amber_soft"]}.get(tone, PALETTE["paper"])
    table = doc.add_table(rows=1, cols=1)
    table.autofit = False
    _no_borders(table)
    cell = table.rows[0].cells[0]
    cell.width = Cm(16.6)
    _shade(cell, fill)
    _cell_margins(cell, top=140, bottom=140, left=180, right=180)
    # 左侧色条
    tc_pr = cell._tc.get_or_add_tcPr()
    bdr = OxmlElement("w:tcBorders")
    left = OxmlElement("w:left")
    left.set(qn("w:val"), "single")
    left.set(qn("w:sz"), "18")
    left.set(qn("w:space"), "0")
    left.set(qn("w:color"), PALETTE["ochre"] if tone == "paper" else PALETTE.get("green" if tone == "green" else "ochre"))
    bdr.append(left)
    tc_pr.append(bdr)
    para = cell.paragraphs[0]
    para.paragraph_format.space_after = Pt(2)
    if title:
        tr = para.add_run(title)
        _set_run_font(tr, east="微软雅黑", ascii_font="Calibri", size=10, bold=True, color=PALETTE["green"])
    p2 = cell.add_paragraph()
    p2.paragraph_format.space_after = Pt(0)
    p2.paragraph_format.line_spacing = 1.4
    br = p2.add_run(body)
    _set_run_font(br, east="宋体", ascii_font="Calibri", size=9.5, color=PALETTE["ink"])
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(2)


def add_paragraph(doc, text: str = "", *, size: float = 10.5, bold: bool = False,
                  color: str | None = None, east: str = "宋体", italic: bool = False,
                  space_after: float = 4) -> Any:
    from docx.shared import Pt

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.45
    if text:
        r = p.add_run(text)
        _set_run_font(r, east=east, ascii_font="Calibri", size=size, bold=bold, color=color or PALETTE["ink"], italic=italic)
    return p


def add_bullet(doc, text: str, *, bold_prefix: str = "", color: str | None = None, size: float = 10) -> Any:
    from docx.shared import Pt

    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(2.5)
    p.paragraph_format.line_spacing = 1.4
    if bold_prefix:
        r = p.add_run(bold_prefix)
        _set_run_font(r, east="微软雅黑", ascii_font="Calibri", size=size, bold=True, color=PALETTE["green"])
    r = p.add_run(text)
    _set_run_font(r, east="宋体", ascii_font="Calibri", size=size, color=color or PALETTE["ink"])
    return p
