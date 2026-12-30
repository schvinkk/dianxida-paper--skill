"""论文体检 2.0：标题模糊匹配、摘要/关键词、图表引用、表达提示与 Word 报告。"""
from __future__ import annotations

import io
import json

from docx import Document

from helpers import api_client, run_async
from paperforge.cli import main as cli_main
from paperforge.preflight import preflight_document, preflight_text
from paperforge.preflight_docx import render_preflight_docx


V2_PARAS = [
    "县域电商高质量发展研究",
    "摘要：本文以县域电商为研究对象，基于 2020—2024 年的面板数据，采用固定效应模型与中介效应模型，考察物流基础设施、数字技能与产业集聚对县域电商发展质量的影响机制。研究发现物流基础设施显著提升电商交易规模，数字技能发挥部分中介作用，产业集聚具有正向调节效应，结论可为县域政府制定电商扶持政策提供参考。",
    "关键词：县域电商；高质量发展；物流基础设施；数字技能；产业集聚",
    "第一章 绪论",
    "已有研究讨论了基础设施对电商的影响[1]，也有研究强调数字素养的作用（王明，2021）。本文进一步检验其作用机制。",
    "第二章 文献综述",
    "现有文献主要从基础设施、人力资本与产业环境三个角度展开，但对县域尺度的机制分析仍不充分[2]。",
    "第三章 研究设计",
    "本文选取临沧市各县区 2020—2024 年面板数据，构建固定效应模型与中介效应模型，变量测度与数据来源详见正文说明。",
    "第四章 实证结果与分析",
    "表 1 报告了基准回归结果，物流基础设施的系数在 1% 水平上显著为正[3]。表 2 列示了稳健性检验结果。",
    "表 1 基准回归结果",
    "图 1 机制路径图",
    "综上所述，本文认为该结论具有一定参考价值，但研究仍存在样本范围的局限，需要进一步讨论。",
    "第五章 结果与讨论",
    "上述发现与已有研究相互印证。需要指出的是，部分结论受样本时间跨度限制，外推时应当谨慎。",
    "第六章 结论与政策建议",
    "本文认为物流基础设施是县域电商发展的基础约束，数字技能是重要传导机制，产业集聚强化了基础设施的溢出效应。政策上应完善物流体系并加强数字技能培训。",
    "参考文献",
    "[1] 张伟, 刘洋. 数字经济背景下县域电商发展路径研究[J]. 商业经济研究, 2023, 42(8): 112-115.",
    "[2] 王明. 农村物流基础设施对农产品上行的影响. 农业经济问题, 2021, 43(5): 88-96.",
    "[3] 李华, 陈静. 数字素养与农户电商参与行为[J]. 中国农村经济, 2022, 38(3): 45-58.",
    "[4] 李华, 陈静. 数字素养与农户电商参与行为[J]. 中国农村经济, 2022, 38(3): 45-58.",
    "[5] 赵强. 产业集聚与县域电子商务发展[J]. 经济地理, 2024, 44(2): 130-138.",
    "[7] 周敏. 乡村振兴视域下农村电商高质量发展研究[D]. 昆明: 云南大学, 2022.",
]
V2_TEXT = "\n".join(V2_PARAS)


def _make_docx(paragraphs: list[str]) -> bytes:
    doc = Document()
    doc.add_paragraph(paragraphs[0], style="Title")
    for p in paragraphs[1:]:
        if p.startswith("第") and "章" in p[:6]:
            doc.add_heading(p, level=1)
        elif p in {"摘要：本文以县域电商为研究对象，基于 2020—2024 年的面板数据，采用固定效应模型与中介效应模型，考察物流基础设施、数字技能与产业集聚对县域电商发展质量的影响机制。研究发现物流基础设施显著提升电商交易规模，数字技能发挥部分中介作用，产业集聚具有正向调节效应，结论可为县域政府制定电商扶持政策提供参考。", "参考文献"}:
            doc.add_paragraph(p)
        else:
            doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_preflight_v2_recognizes_fuzzy_sections_and_abstract_keywords():
    report = preflight_text(V2_TEXT, filename="县域电商研究.docx", source_format="docx", headings=None)
    found = {s["key"]: s for s in report["structure"]["sections"]}
    assert found["results"]["found"] and "实证结果与分析" in found["results"]["heading"]
    assert found["discussion"]["found"] and "结果与讨论" in found["discussion"]["heading"]
    assert found["conclusion"]["found"] and "结论与政策建议" in found["conclusion"]["heading"]
    assert report["engineVersion"] == "preflight-2.0"
    assert report["structure"]["abstract"]["found"] and report["structure"]["abstract"]["chars"] >= 120
    assert report["structure"]["keywords"]["count"] == 5
    assert "县域电商" in report["structure"]["keywords"]["items"]
    assert not any(m["key"] == "results" for m in report["structure"]["missing"])


def test_preflight_v2_citation_mixed_style_duplicates_gaps_and_order():
    report = preflight_text(V2_TEXT, filename="县域电商研究.docx", source_format="docx", headings=None)
    ci = report["citations"]
    # 同时出现 [n] 与（作者，年份）时，仍应核对整条未引用文献
    assert ci["numberedCitationCount"] >= 3
    assert ci["authorYearCitationCount"] >= 1
    assert ci["unusedReferences"] and 4 in ci["unusedReferences"] and 5 in ci["unusedReferences"]
    assert ci["duplicateReferenceCount"] >= 1
    assert ci["referenceNumberGaps"] == [6]
    codes = {i["code"] for i in ci["issues"]}
    assert {"mixed_citation_style", "duplicate_references", "reference_number_gap", "reference_not_cited"}.issubset(codes)


def test_preflight_v2_expression_and_figure_table_checks():
    paras = [
        "摘要：本文研究县域电商发展问题，基于面板数据与访谈资料分析基础设施、数字技能与产业集聚的影响机制，研究发现物流条件改善能够显著提升电商交易规模。",
        "关键词：县域电商；物流基础设施；产业集聚",
        "第一章 绪论",
        "我觉得这个问题非常重要[1]，而且绝对正确。综上所述，这个结论很有意义。",
        "第二章 研究方法",
        "本文选取三个县区开展调研，采用回归分析检验研究假设，样本与变量说明如下。",
        "第三章 结果与分析",
        "如表 1 所示，物流基础设施的系数显著为正[1]。表 3 也给出了分组结果，图 1 展示了机制路径。",
        "表 1 基准回归结果",
        "表 1 基准回归结果（重复）",
        "图 2 机制路径图",
        "第四章 结论",
        "物流基础设施能够显著提升县域电商发展质量，应完善县乡村三级物流体系并加强数字技能培训。",
        "参考文献",
        "[1] 张伟. 县域电商研究[J]. 商业经济研究, 2023(8): 10-15.",
    ]
    report = preflight_text("\n".join(paras), filename="问题论文.txt", source_format="txt")
    wr = report["writing"]
    style_codes = {i["code"] for i in wr["issues"]}
    assert {"colloquial_expressions", "absolute_expressions", "template_expressions"}.issubset(style_codes)
    style_labels = {h["label"] for h in wr["styleHits"]}
    assert {"口语化表达", "空泛套话", "绝对化表述"}.issubset(style_labels)
    ft = report["compliance"]["figuresTables"]
    ft_codes = {i["code"] for i in ft["issues"]}
    assert "duplicate_captions" in ft_codes
    assert "caption_never_referenced" in ft_codes
    assert "caption_missing" in ft_codes  # 正文提到表 3 但没有对应标题
    checks = {c["code"]: c for c in report["compliance"]["checks"]}
    assert checks["figures_tables"]["passed"] is False
    assert any(a["title"] == "减少口语化表达" for a in report["actions"])


def test_preflight_v2_docx_report_is_editable_and_api_supports_docx(bundles):
    data = _make_docx(V2_PARAS)
    report = preflight_document(data, "我的毕业论文.docx")
    out = render_preflight_docx(report)
    assert out[:2] == b"PK"
    doc = Document(io.BytesIO(out))
    text = "\n".join(p.text for p in doc.paragraphs) + "\n" + "\n".join(
        cell.text for table in doc.tables for row in table.rows for cell in row.cells
    )
    assert "论文体检报告" in text and "优先修改清单" in text and "参考文献" in text
    assert "preflight-2.0" in text
    assert "我的毕业论文" not in text  # 文件名脱敏
    assert len(doc.tables) >= 6

    b = bundles(subdir="preflight_v2")

    async def scenario():
        async with api_client(b.app) as client:
            r = await client.post(
                "/api/preflight/upload",
                data={"format": "docx"},
                files={"file": ("我的毕业论文.docx", data, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 200, r.text
            assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.wordprocessingml.document")
            assert "paperforge-preflight-report.docx" in r.headers["content-disposition"]
            parsed = Document(io.BytesIO(r.content))
            table_text = "\n".join(cell.text for table in parsed.tables for row in table.rows for cell in row.cells)
            assert "综合得分" in "\n".join(p.text for p in parsed.paragraphs) or "综合得分" in table_text
            assert "优先修改清单" in "\n".join(p.text for p in parsed.paragraphs)

            r2 = await client.post(
                "/api/preflight/upload",
                files={"file": ("论文.txt", V2_TEXT.encode("utf-8"), "text/plain")},
            )
            assert r2.status_code == 200
            body = r2.json()
            assert body["engineVersion"] == "preflight-2.0"
            assert body["structure"]["abstract"]["found"]
            json.dumps(body, ensure_ascii=False)

    run_async(scenario())


def test_preflight_v2_cli_outputs_docx(tmp_path):
    src = tmp_path / "论文.docx"
    src.write_bytes(_make_docx(V2_PARAS))
    docx_out = tmp_path / "体检报告.docx"
    json_out = tmp_path / "report.json"
    rc = cli_main(["preflight", str(src), "--docx", str(docx_out), "--json", str(json_out), "--no-disclaimer"])
    assert rc == 0
    assert docx_out.read_bytes()[:2] == b"PK"
    loaded = json.loads(json_out.read_text(encoding="utf-8"))
    assert loaded["engineVersion"] == "preflight-2.0"
    assert "优先修改清单" in "\n".join(p.text for p in Document(str(docx_out)).paragraphs)
