"""免费论文体检：结构、引用、行文与学术规范预检。"""
from __future__ import annotations

import io
import json

from docx import Document

from helpers import api_client, run_async
from paperforge.cli import main as cli_main
from paperforge.preflight import preflight_document, preflight_text


GOOD_PARAS = [
    "县域电商高质量发展的影响因素研究",
    "摘要",
    "随着数字经济向县域下沉，电商逐渐成为推动乡村振兴的重要力量。本文以滇西地区为例，结合问卷调查与案例访谈，分析数据要素对县域电商高质量发展的影响机制。研究发现，数据要素通过降低交易成本、提升供应链协同效率促进电商发展。",
    "关键词：县域电商；数据要素；乡村振兴",
    "第一章 绪论",
    "县域电商是数字乡村建设的重要组成部分。现有研究多从基础设施角度展开，对数据要素作用机制关注不足[1]。本文试图回答数据要素如何影响县域电商发展这一问题，具有理论与实践意义。",
    "第二章 文献综述",
    "已有研究主要从数字基础设施、平台赋能与农户参与三个方面讨论农村电商发展。张三（2021）强调数字基础设施的支撑作用，李四（2020）关注平台组织的渠道价值。总体来看，现有文献对数据要素的微观机制解释仍不充分。",
    "第三章 研究方法",
    "本文选取滇西地区三个县域电商示范县开展调研，发放问卷 420 份，回收有效问卷 388 份。同时访谈电商企业负责人与农户 24 人，采用回归分析与案例比较相结合的方法检验研究假设。",
    "第四章 结果与分析",
    "实证结果表明，数据资源供给水平每提高一个标准差，县域电商销售额提升约 12.4%。访谈资料显示，数据要素主要通过降低交易成本、优化库存配置与提升供应链协同效率三条路径发挥作用[2]。",
    "第五章 讨论",
    "上述发现与张三（2021）关于数字基础设施的研究相互印证，同时补充了数据要素作用机制的微观证据。研究结果提示，县域电商政策应从单纯设施建设转向数据治理与人才培育并重。",
    "第六章 结论",
    "本文基于滇西三县调研数据，分析了数据要素对县域电商高质量发展的影响机制。研究认为，应加强数据基础设施建设、完善数据治理规则并培养数字人才。受样本范围限制，结论外推需谨慎。",
    "参考文献",
    "[1] 张三. 数字乡村建设与农村电商发展[J]. 农业经济问题, 2021(3): 12-18.",
    "[2] 李四. 县域电商高质量发展研究[M]. 北京: 人民出版社, 2020.",
]
GOOD_TEXT = "\n".join(GOOD_PARAS)


def _make_docx(paragraphs: list[str]) -> bytes:
    doc = Document()
    doc.add_paragraph(paragraphs[0], style="Title")
    i = 1
    while i < len(paragraphs):
        p = paragraphs[i]
        if p in {"摘要", "参考文献"} or p.startswith(("第一章", "第二章", "第三章", "第四章", "第五章", "第六章")):
            doc.add_heading(p, level=1)
        else:
            doc.add_paragraph(p)
        i += 1
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_preflight_complete_thesis_scores_well():
    report = preflight_text(GOOD_TEXT, filename="县域电商研究.docx", source_format="docx", headings=None)
    assert report["score"] >= 78, report
    assert report["grade"] in {"规范良好", "基本规范"}
    assert report["structure"]["presentCount"] >= 8
    assert not report["citations"]["missingReferences"]
    assert report["citations"]["referenceCount"] == 2
    assert report["citations"]["inTextCitationCount"] >= 2
    dims = {d["key"]: d for d in report["dimensions"]}
    assert set(dims) == {"structure", "citations", "writing", "compliance"}
    assert dims["structure"]["max"] == 40 and dims["citations"]["max"] == 25
    assert report["actions"][-1]["ctaHref"] == "#/home"


def test_preflight_flags_structure_citation_and_placeholders():
    text = "\n".join([
        "摘要",
        "本文研究县域电商，但结论尚未完成。",
        "第一章 绪论",
        "已有研究表明数据要素很重要[1]，但另一项研究[9]尚未核验。此处填写研究意义。",
        "重复的一段说明文字用于模拟误粘贴造成的内容重复问题，长度超过三十个字符。",
        "重复的一段说明文字用于模拟误粘贴造成的内容重复问题，长度超过三十个字符。",
        "参考文献",
        "[1] 张三. 县域电商研究. 经济研究, 2022.",
        "[2] 李四. 农村电商报告[J]. 商业经济, 2021(2): 20-25.",
        "[3] 王五. 数字乡村研究[J]. 农业经济, 2020(4): 10-15.",
    ])
    report = preflight_text(text, filename="问题论文.txt", source_format="txt")
    assert report["score"] < 70
    missing_keys = {m["key"] for m in report["structure"]["missing"]}
    assert {"keywords", "methods", "results", "conclusion"}.issubset(missing_keys)
    assert 9 in report["citations"]["missingReferences"]
    assert 2 in report["citations"]["unusedReferences"]
    codes = {issue["code"] for issue in report["citations"]["issues"]}
    assert "cited_but_missing" in codes and "missing_type_marker" in codes
    assert report["compliance"]["placeholderHits"]
    assert report["compliance"]["duplicateParagraphCount"] >= 1
    titles = [a["title"] for a in report["actions"]]
    assert any("参考文献" in t for t in titles)
    assert any("占位" in t for t in titles)
    assert all(a["priority"] == i for i, a in enumerate(report["actions"], 1))


def test_preflight_text_handles_english_and_author_year():
    text = "\n".join([
        "Abstract",
        "This paper studies digital commerce in county areas. We use survey data from three counties.",
        "Keywords: e-commerce; digital economy; rural development",
        "1. Introduction",
        "Digital commerce has become an important driver of rural development (Zhang, 2021).",
        "2. Methods",
        "We collected 388 valid questionnaires and interviewed 24 managers.",
        "3. Results",
        "The results show that data access improves sales performance by 12%.",
        "4. Conclusion",
        "Data governance and talent training should be strengthened in county e-commerce policy.",
        "References",
        "Zhang, S. Digital villages and rural e-commerce[J]. Agricultural Economics, 2021, 3: 12-18.",
    ])
    report = preflight_text(text, filename="paper.md", source_format="markdown")
    found = {s["key"] for s in report["structure"]["sections"] if s["found"]}
    assert {"abstract", "keywords", "intro", "methods", "results", "conclusion", "references"}.issubset(found)
    assert report["citations"]["authorYearCitationCount"] >= 1
    assert report["citations"]["referenceCount"] >= 1


def test_preflight_document_reads_docx_heading_styles_and_markdown_report():
    data = _make_docx(GOOD_PARAS)
    report = preflight_document(data, "我的毕业论文.docx")
    outline_titles = [o["title"] for o in report["structure"]["outline"]]
    assert any("绪论" in t for t in outline_titles)
    assert report["file"]["format"] == "docx"
    assert report["file"]["name"].endswith(".docx") and "我的毕业论文" not in report["file"]["name"]
    md = report["markdown"]
    assert "# PaperForge 论文体检报告" in md
    assert "## 一、维度得分" in md and "## 六、优先修改清单" in md
    # JSON 可序列化
    json.dumps(report, ensure_ascii=False)


def test_preflight_api_is_public_memory_only_and_supports_markdown(bundles):
    b = bundles(subdir="preflight")
    data = _make_docx(GOOD_PARAS)

    async def scenario():
        async with api_client(b.app) as client:
            r = await client.post(
                "/api/preflight/upload",
                files={"file": ("我的毕业论文.docx", data, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["score"] == float(body["score"]) and len(body["dimensions"]) == 4
            assert body["structure"]["presentCount"] >= 8
            assert body["markdown"].startswith("# PaperForge 论文体检报告")
            assert "我的毕业论文" not in body["file"]["name"]

            r = await client.post(
                "/api/preflight/upload",
                data={"format": "md"},
                files={"file": ("论文.txt", GOOD_TEXT.encode("utf-8"), "text/plain")},
            )
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("text/markdown")
            assert "paperforge-preflight.md" in r.headers["content-disposition"]
            assert r.text.startswith("# PaperForge 论文体检报告")

            r = await client.post("/api/preflight/upload", files={"other": (None, "1")})
            assert r.status_code == 400 and r.json()["code"] == "file_required"

            r = await client.post(
                "/api/preflight/upload",
                files={"file": ("malware.exe", b"MZ binary", "application/octet-stream")},
            )
            assert r.status_code == 400 and r.json()["code"] == "document_parse_error"

            # 免费体检不创建用户 / 任务 / 检测记录
            r = await client.get("/api/tasks")
            assert r.status_code == 401  # 需登录，且体检接口无需创建账号

    run_async(scenario())


def test_preflight_cli_outputs_json_and_markdown(tmp_path):
    src = tmp_path / "论文.txt"
    src.write_text(GOOD_TEXT, encoding="utf-8")
    json_out = tmp_path / "report.json"
    md_out = tmp_path / "report.md"
    rc = cli_main(["preflight", str(src), "--json", str(json_out), "--md", str(md_out), "--no-disclaimer"])
    assert rc == 0
    assert json.loads(json_out.read_text(encoding="utf-8"))["score"] >= 75
    assert md_out.read_text(encoding="utf-8").startswith("# PaperForge 论文体检报告")
