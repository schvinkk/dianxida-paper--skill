from __future__ import annotations

import io
import json

import httpx
import pytest
from docx import Document

from paperforge.academic import AcademicRecord, AcademicSourcesClient, clear_academic_cache
from paperforge.aigc import ExternalAIGCError, ExternalAIGCProvider, detect_heuristic, run_aigc
from paperforge.profile import get_builtin_profile, parse_requirements_docx
from paperforge.rewrite import RewriteError, rewrite_docx, rewrite_text
from paperforge.similarity import SimilarityEngine, SourceDocument
from paperforge.text import DocumentParseError, count_words, mask_filename, parse_document


# ---------------------------------------------------------------------------
# 文本解析
# ---------------------------------------------------------------------------


def test_text_parse_txt_md_and_count_words():
    data = "摘要：本文研究数据要素。\n第一章 绪论\nData element & digital economy 2026.".encode("utf-8")
    parsed = parse_document(data, "论文.txt")
    assert parsed.source_format == "txt"
    assert parsed.chinese_chars > 5 and parsed.latin_tokens >= 4
    assert parsed.word_count == parsed.chinese_chars + parsed.latin_tokens
    md = parse_document("# 标题\n\n正文内容，测试 Markdown。".encode("gb18030"), "a.md")
    assert md.source_format == "markdown"
    assert "正文内容" in md.text


def test_text_parse_docx_and_title_hint():
    doc = Document()
    doc.add_paragraph("基于数据要素的县域电商研究")
    doc.add_paragraph("摘要")
    doc.add_paragraph("本文研究数据要素对县域电商高质量发展的影响机制与路径。")
    doc.add_paragraph("关键词：数据要素；县域电商")
    buf = io.BytesIO()
    doc.save(buf)
    parsed = parse_document(buf.getvalue(), "我的论文终稿_张三.docx")
    assert parsed.source_format == "docx"
    assert parsed.title_hint == "基于数据要素的县域电商研究"
    assert parsed.word_count > 20
    assert "数据要素" in parsed.text


def test_text_parse_pdf_smoke():
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, "This is a sample thesis PDF with enough readable English text for parsing.")
    c.drawString(72, 700, "A second line to guarantee the text length threshold is satisfied.")
    c.showPage()
    c.save()
    parsed = parse_document(buf.getvalue(), "paper.pdf")
    assert parsed.source_format == "pdf"
    assert parsed.page_count == 1
    assert "sample thesis PDF" in parsed.text


def test_text_rejects_unsafe_or_invalid_files():
    with pytest.raises(DocumentParseError):
        parse_document(b"", "a.txt")
    with pytest.raises(DocumentParseError):
        parse_document(b"abc", "a.doc")
    with pytest.raises(DocumentParseError):
        parse_document(b"abc", "a.exe")
    with pytest.raises(DocumentParseError):
        parse_document(b"not a docx", "a.docx")
    with pytest.raises(DocumentParseError):
        parse_document(b"not a pdf", "a.pdf")
    with pytest.raises(DocumentParseError):
        parse_document(b"short", "a.txt", max_bytes=2)


def test_mask_filename_and_count_words():
    assert mask_filename("张三的毕业论文终稿.docx") == "张三***.docx"
    assert mask_filename("C:\\Users\\x\\secret_name.pdf") == "se***.pdf"
    assert mask_filename("") == "document"
    wc, zh, en = count_words("你好，world 2026！")
    assert zh == 2 and en == 2 and wc == 4


# ---------------------------------------------------------------------------
# 相似度引擎
# ---------------------------------------------------------------------------


def test_similarity_against_library_and_citation_rate():
    engine = SimilarityEngine()
    library_text = "数据要素具有非竞争性、可复制性和规模报酬递增等特征，能够通过降低交易成本推动经济高质量发展。" * 2
    query = (
        "数据要素具有非竞争性、可复制性和规模报酬递增等特征，能够通过降低交易成本推动经济高质量发展。"
        "此外，本文补充了针对县域电商的实地调研数据与案例分析，这些内容完全独立完成。"
    )
    res = engine.against_library(query, [SourceDocument(id="lib-1", title="往届论文", text=library_text, source_type="private_library")])
    assert res["similarity"] > 40
    assert res["matchedChars"] > 30
    assert res["sources"][0]["sourceType"] == "private_library"
    assert res["fragments"] and res["fragments"][0]["sourceTitle"] == "往届论文"
    assert res["libraryDocCount"] == 1
    assert 0 <= res["citationRate"] <= 100


def test_similarity_empty_library_and_unrelated_text():
    engine = SimilarityEngine()
    empty = engine.against_library("任意文本内容用于测试空库行为", [])
    assert empty["similarity"] == 0.0 and empty["fragments"] == []
    assert "为空" in empty["note"]
    res = engine.check("今天天气晴朗，我准备去公园散步并阅读一本小说。", [SourceDocument(id="x", title="无关", text="量子力学中的波函数满足薛定谔方程，描述微观粒子状态演化的规律。", source_type="private_library")])
    assert res["similarity"] == 0.0 and res["sources"] == []


def test_similarity_horizontal_duplicate_and_partial():
    engine = SimilarityEngine()
    a = "数据要素赋能县域电商高质量发展，推动产业结构升级与乡村振兴战略实施。" * 2
    b = "数据要素赋能县域电商高质量发展，推动产业结构升级与乡村振兴战略实施。" * 2
    c = "完全不同的另一篇课程论文，讨论城市公共交通调度优化与碳排放测算方法。"
    res = engine.horizontal_check(
        [
            {"id": "doc-1", "title": "论文A", "text": a},
            {"id": "doc-2", "title": "论文B", "text": b},
            {"id": "doc-3", "title": "论文C", "text": c},
        ]
    )
    assert res["documentCount"] == 3
    assert res["pairs"][0]["similarity"] == 100.0
    assert res["pairs"][0]["docAId"] == "doc-1"
    assert res["byDoc"][0]["maxSimilarity"] == 100.0
    assert len(res["byDoc"]) == 3
    # 只有 A/B 构成高相似对
    assert all(p["similarity"] < 10 for p in res["pairs"][1:])


# ---------------------------------------------------------------------------
# 公开学术源
# ---------------------------------------------------------------------------


def test_academic_combined_check_with_mock_transport():
    clear_academic_cache()
    abstract_sentence = "Data elements improve county e-commerce development through digital infrastructure."

    def handler(request: httpx.Request) -> httpx.Response:
        if "openalex" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "display_name": "Data Elements and County E-commerce",
                            "abstract_inverted_index": {"Data": [0], "elements": [1], "improve": [2], "county": [3], "e-commerce": [4]},
                            "doi": "https://doi.org/10.1/abc",
                            "publication_year": 2024,
                            "authorships": [{"author": {"display_name": "Alice Zhang"}}],
                            "primary_location": {"source": {"display_name": "Journal of Digital Economy"}, "landing_page_url": "https://example.org/paper"},
                        }
                    ]
                },
            )
        if "crossref" in str(request.url):
            return httpx.Response(503, json={})
        return httpx.Response(200, json={"data": []})

    client = AcademicSourcesClient(transport=httpx.MockTransport(handler))
    try:
        res = client.combined_check(abstract_sentence * 2, title_hint="Data Elements and County E-commerce")
        assert res["status"] == "partial"
        assert res["recordCount"] == 1
        assert res["providerStatuses"]["openalex"]["status"] == "ok"
        assert res["providerStatuses"]["crossref"]["status"] == "failed"
        assert res["similarity"] > 0
        assert res["sources"][0]["sourceType"] == "academic"
        assert "不替代" in res["note"]
    finally:
        client.close()

    # 全部失败 → failed 且带可解释错误
    client2 = AcademicSourcesClient(transport=httpx.MockTransport(lambda req: httpx.Response(500, json={})))
    try:
        failed = client2.combined_check("某段论文文本" * 10)
        assert failed["status"] == "failed" and failed["error"]
    finally:
        client2.close()
        clear_academic_cache()


def test_academic_combined_with_records():
    clear_academic_cache()
    client = AcademicSourcesClient(transport=httpx.MockTransport(lambda req: httpx.Response(200, json={})))
    try:
        rec = AcademicRecord(provider="openalex", title="数据要素与县域电商", abstract="数据要素通过降低交易成本推动县域电商高质量发展。", url="https://example.org/x", doi="10.1/x")
        res = client.combined_check_with_records("数据要素通过降低交易成本推动县域电商高质量发展，这是本文核心观点。" * 2, [rec])
        assert res["status"] == "ok"
        assert res["recordCount"] == 1
        assert res["similarity"] > 50
    finally:
        client.close()


# ---------------------------------------------------------------------------
# AIGC 预检
# ---------------------------------------------------------------------------


def test_aigc_heuristic_orders_human_lower_than_template_ai():
    human = "我昨天去了趟菜市场，买了些青菜和豆腐。回家路上遇到老同学，我们聊了半小时近况，还约好周末一起爬山。"
    ai = (
        "综上所述，数字化转型不仅提升了企业运营效率，而且推动了组织结构优化。"
        "首先，数据要素赋能业务流程再造；其次，人工智能技术促进决策科学化；最后，组织文化变革保障了转型持续推进。"
    )
    h = detect_heuristic(human)
    a = detect_heuristic(ai)
    assert 0 <= h["score"] <= 100 and 0 <= a["score"] <= 100
    assert a["score"] > h["score"]
    assert a["band"] in ("low", "medium", "high")
    assert h["disclaimers"] and a["suggestions"] is not None


def test_aigc_external_provider_and_fallback():
    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer test-key"
        return httpx.Response(200, json={"data": {"score": 0.73}})

    prov = ExternalAIGCProvider("https://aigc.example.test/detect", "test-key", transport=httpx.MockTransport(ok_handler))
    out = run_aigc("任意待检文本" * 10, prov)
    assert out["score"] == 73.0 and out["external"] is True and out["provider"] == "external_aigc"
    assert out["fallback"] is False

    def bad_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={})

    bad = ExternalAIGCProvider("https://aigc.example.test/detect", "k", transport=httpx.MockTransport(bad_handler))
    fb = run_aigc("任意待检文本" * 10, bad)
    assert fb["fallback"] is True
    assert fb["provider"] == "local_heuristic_fallback"
    assert "外部 AIGC 服务" in fb["externalError"]
    with pytest.raises(ExternalAIGCError):
        ExternalAIGCProvider("", "k").detect("abc")


# ---------------------------------------------------------------------------
# 辅助改写
# ---------------------------------------------------------------------------


def test_rewrite_text_local_preserves_protected_tokens():
    text = (
        "综上所述，数据要素显著提升县域电商效率。首先，完善基础设施；其次，培养数字人才；最后，优化治理机制。"
        "研究表明，2024年样本企业营收增长12.5%[1]，“高质量发展”成为核心目标。"
    )
    res = rewrite_text(text, "deep")
    assert res["changed"] is True and res["changesCount"] >= 2
    out = res["rewrittenText"]
    for must in ("2024", "12.5%", "[1]", "“高质量发展”"):
        assert must in out
    assert "综上所述" not in out
    assert res["disclaimers"]
    # 超长拒绝
    with pytest.raises(RewriteError):
        rewrite_text("字" * 60001, "light")


def test_rewrite_text_llm_success_and_fallback():
    class FakeLLM:
        def rewrite(self, text, mode):
            return text.replace("综上所述", "总体来看")

    res = rewrite_text("综上所述，数据要素显著提升效率。", "balanced", llm=FakeLLM())
    assert res["engine"] == "llm" and res["changed"] is True and "综上所述" not in res["rewrittenText"]

    class BadLLM:
        def rewrite(self, text, mode):
            return "丢失了全部数字与引用标注。"

    res2 = rewrite_text("研究表明增长12%[1]非常显著，综上所述具有重要价值。", "balanced", llm=BadLLM())
    assert res2["engine"] == "local_rule" and res2.get("fallback") is True


def test_rewrite_docx_keeps_structure_and_changes_body():
    doc = Document()
    doc.add_heading("第一章 绪论", level=1)
    doc.add_paragraph("综上所述，数据要素显著提升县域电商发展效率，因此本研究具有重要的现实意义。")
    doc.add_paragraph("参考文献")
    doc.add_paragraph("[1] 张三. 数据要素研究[J]. 2025.")
    t = doc.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "固定表格"
    t.cell(0, 1).text = "不得改写"
    buf = io.BytesIO()
    doc.save(buf)
    out_bytes, report = rewrite_docx(buf.getvalue(), "deep")
    assert report["changed"] is True and report["changedParagraphs"] == 1
    out = Document(io.BytesIO(out_bytes))
    assert out.paragraphs[0].text == "第一章 绪论"
    assert "综上所述" not in out.paragraphs[1].text
    assert out.paragraphs[2].text == "参考文献"
    assert out.paragraphs[3].text.startswith("[1] 张三")
    assert out.tables[0].cell(0, 0).text == "固定表格"
    with pytest.raises(RewriteError):
        rewrite_docx(b"not docx", "light")


# ---------------------------------------------------------------------------
# 学校规则解析 + 排版引擎
# ---------------------------------------------------------------------------


def _requirements_docx() -> bytes:
    doc = Document()
    doc.add_heading("滇西应用技术大学本科毕业论文格式要求", 0)
    doc.add_paragraph("一、页面设置：A4纸，上边距2.5cm，下边距2.5cm，左边距3cm，右边距2cm，行距1.25倍，双面印刷。")
    doc.add_paragraph("二、正文：中文采用宋体小四号，英文采用Times New Roman，首行缩进2字符，行距1.25倍。")
    doc.add_paragraph("三、一级标题：黑体三号，加粗，居中，段前12磅，段后6磅，行距1.25倍。")
    doc.add_paragraph("四、二级标题：黑体四号，左对齐，段前6磅，段后6磅。")
    doc.add_paragraph("五、表格采用三线表，图题在下，表题在上，页眉从正文开始使用一级标题。")
    doc.add_paragraph("六、封面字段：学院、专业、班级、姓名、学号、指导教师、日期。")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_parse_requirements_docx_extracts_rules():
    res = parse_requirements_docx(_requirements_docx())
    profile = res["profile"]
    assert res["parsedCount"] >= 8
    assert profile["school"] == "滇西应用技术大学"
    assert profile["page"]["margin_top_cm"] == 2.5
    assert profile["page"]["margin_left_cm"] == 3.0
    assert profile["options"]["three_line_tables"] is True
    assert profile["fonts"]["body_east"] == "宋体"
    assert res["evidence"] and res["note"]
    # 校验 JSON 可序列化（供前端展示）
    json.dumps(res, ensure_ascii=False)


def _thesis_docx() -> bytes:
    doc = Document()
    for line in (
        "滇西应用技术大学本科毕业论文",
        "基于数据要素的县域电商高质量发展研究",
        "学院：",
        "专业：",
        "姓名：",
        "学号：",
        "指导教师：",
        "日期：",
    ):
        doc.add_paragraph(line)
    doc.add_paragraph("摘 要")
    doc.add_paragraph("随着数字经济快速发展，县域电商成为推动乡村振兴的重要力量。本文以滇西地区为例，分析数据要素对电商高质量发展的影响机制，并提出对策建议。")
    doc.add_paragraph("关键词：数据要素；县域电商；高质量发展")
    doc.add_paragraph("目 录")
    doc.add_paragraph("第一章 绪论\t1")
    doc.add_paragraph("1.1 研究背景\t1")
    doc.add_paragraph("第二章 理论基础与文献综述\t3")
    doc.add_paragraph("第三章 研究设计\t5")
    doc.add_paragraph("第四章 实证分析\t7")
    doc.add_paragraph("第五章 结论与建议\t9")
    doc.add_paragraph("参考文献\t11")
    doc.add_paragraph("致谢\t12")
    doc.add_paragraph("第一章 绪论")
    doc.add_paragraph("1.1 研究背景")
    doc.add_paragraph("随着数字经济快速发展，县域电商成为推动乡村振兴的重要力量。学术界围绕数据要素与电商发展开展了大量研究，但针对滇西地区县域的实证分析仍然不足。本文拟从数据要素视角出发，探讨县域电商高质量发展的路径与机制。")
    doc.add_paragraph("1.2 研究意义")
    doc.add_paragraph("本研究有助于丰富数据要素与县域电商的理论研究，并为地方政府和企业提供决策参考。")
    doc.add_paragraph("第二章 理论基础与文献综述")
    doc.add_paragraph("2.1 数据要素理论")
    doc.add_paragraph("数据要素具有非竞争性、可复制性和规模报酬递增等特征，能够通过降低交易成本、优化资源配置推动经济高质量发展。")
    doc.add_paragraph("第三章 研究设计")
    doc.add_paragraph("3.1 研究方法")
    doc.add_paragraph("本文采用案例分析与问卷调查相结合的方法，选取滇西地区三个县域电商示范县开展调研。")
    table = doc.add_table(rows=2, cols=3)
    for i, v in enumerate(("指标", "均值", "标准差")):
        table.cell(0, i).text = v
    for i, v in enumerate(("电商发展指数", "3.25", "0.68")):
        table.cell(1, i).text = v
    doc.add_paragraph("表3-1 变量描述性统计")
    doc.add_paragraph("第四章 实证分析")
    doc.add_paragraph("4.1 回归结果")
    doc.add_paragraph("回归结果显示，数据要素水平每提升一个单位，县域电商发展指数平均提高0.32个单位，且在1%水平上显著。")
    doc.add_paragraph("第五章 结论与建议")
    doc.add_paragraph("5.1 研究结论")
    doc.add_paragraph("研究表明，数据要素对县域电商高质量发展具有显著促进作用，应加强数字基础设施建设与人才培养。")
    doc.add_paragraph("参考文献")
    doc.add_paragraph("[1] 张三. 数字经济与县域电商发展研究[J]. 经济研究, 2025, 12(3): 45-58.")
    doc.add_paragraph("[2] 李四. 数据要素驱动乡村振兴的机制分析[J]. 管理世界, 2024, 40(6): 12-25.")
    doc.add_paragraph("致谢")
    doc.add_paragraph("感谢指导老师在论文写作过程中给予的悉心指导与帮助。")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_format_docx_dxat_end_to_end():
    from paperforge.formatting.formatter import format_docx

    metadata = {
        "college": "经济管理学院",
        "major": "电子商务",
        "student_name": "张三",
        "student_id": "2022123456",
        "advisor": "李四",
        "date": "2026年6月",
    }
    out, report = format_docx(_thesis_docx(), "dxat", metadata=metadata)
    assert report["success"] is True and report["allPassed"] is True
    assert report["profile"]["id"] == "dxat"
    checks = {c["id"]: c for c in report["checks"]}
    assert checks["content_integrity"]["passed"] is True
    assert checks["valid_docx"]["passed"] is True
    assert checks["three_line_tables"]["passed"] is True
    assert checks["toc_field"]["passed"] is True
    # 允许提示缺少英文摘要，但不允许出现阻断错误
    assert not report.get("errors")

    out_doc = Document(io.BytesIO(out))
    # 封面元数据已自动填入空字段
    all_text = "\n".join(p.text for p in out_doc.paragraphs)
    assert "张三" in all_text and "2022123456" in all_text and "经济管理学院" in all_text
    # 原正文内容完整保留
    assert "数据要素水平每提升一个单位" in all_text
    # 旧手工目录项被域代码目录替换，目录域存在
    assert "TOC \\o" in out_doc.element.body.xml or "TOC" in out_doc.element.body.xml
    assert "pageRef" in out_doc.element.body.xml or "PAGEREF" in out_doc.element.body.xml
    # 分节：封面、摘要、目录、正文各章等
    assert len(out_doc.sections) >= 4
    # 正文节页脚含 PAGE 域，页眉随一级标题变化
    body_sections = out_doc.sections[2:]
    assert any("PAGE" in s.footer._element.xml for s in body_sections)
    header_texts = [s.header.paragraphs[0].text for s in body_sections if s.header.paragraphs]
    assert header_texts[0] == "绪论"
    assert "理论基础与文献综述" in header_texts
    # 表格具备三线表边框
    tbl_xml = out_doc.tables[0]._tbl.xml
    assert "w:tblBorders" in tbl_xml or "w:tcBorders" in tbl_xml


def test_format_docx_with_generic_and_custom_override():
    from paperforge.formatting import FormatError, format_docx

    out, report = format_docx(_thesis_docx(), "generic")
    assert report["success"] is True
    assert report["profile"]["id"] == "generic"
    assert len(out) > 10000

    profile = get_builtin_profile("dxat")
    profile["page"]["margin_left_cm"] = 2.8
    out2, report2 = format_docx(_thesis_docx(), profile)
    assert report2["success"] is True
    assert "左2.8" in next(c["detail"] for c in report2["checks"] if c["id"] == "page_setup")
    with pytest.raises((FormatError, ValueError)):
        format_docx(b"bad", "dxat")