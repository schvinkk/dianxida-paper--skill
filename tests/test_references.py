"""参考文献工坊：规范化、类型推断、重复/缺项检查、Word 导出与公开 API。"""
from __future__ import annotations

import io
import json

from docx import Document

from helpers import api_client, run_async
from paperforge.cli import main as cli_main
from paperforge.references import analyze_references, extract_references_from_document
from paperforge.references_docx import render_references_docx

SAMPLE = """[1] 张伟, 刘洋. 数字经济背景下县域电商发展路径研究[J]. 商业经济研究, 2023, 42(8): 112-115.
[2] 王明. 农村物流基础设施对农产品上行的影响. 农业经济问题, 2021, 43(5): 88-96.
[3] 李华, 陈静. 数字素养与农户电商参与行为[J]. 中国农村经济, 2022, 38(3): 45-58.
[3] 李华, 陈静. 数字素养与农户电商参与行为[J]. 中国农村经济, 2022, 38(3): 45-58.
4. 周敏. 乡村振兴视域下农村电商高质量发展研究[D]. 昆明: 云南大学, 2022.
[7] 刘芳. 农村电子商务供应链优化研究[M]. 北京: 科学出版社, 2020.
[8] 国家统计局. 统计报告. https://www.stats.gov.cn/report.
"""


def test_references_normalizes_types_and_renumbers():
    report = analyze_references(SAMPLE)
    s = report["stats"]
    assert s["total"] == 7
    assert s["typeInferredCount"] == 2  # 王明（期刊）+ 国家统计局（电子资源）
    assert s["duplicateCount"] == 1
    assert s["missingSourceCount"] == 0
    entries = report["entries"]
    assert entries[1]["typeMarker"] == "[J]" and entries[1]["typeInferred"] is True
    assert "农业经济问题" in entries[1]["normalized"]
    assert entries[6]["typeMarker"] == "[EB/OL]" and "https://www.stats.gov.cn/report" in entries[6]["normalized"]
    assert "https: //" not in entries[6]["normalized"]
    assert entries[4]["typeMarker"] == "[D]" and "云南大学" in entries[4]["normalized"]
    assert entries[5]["typeMarker"] == "[M]" and "科学出版社" in entries[5]["normalized"]
    # 重新编号从 1 连续
    assert [e["number"] for e in entries] == list(range(1, 8))
    assert report["formattedText"].startswith("[1] 张伟, 刘洋.")
    assert "[7] 国家统计局." in report["formattedText"]
    codes = {i["code"] for i in report["issues"]}
    assert {"numbering_duplicate", "numbering_gap", "duplicate_references"}.issubset(codes)
    dup = entries[3]
    assert dup["duplicateOf"] == 3 and any(i["code"] == "duplicate" for i in dup["issues"])
    assert report["markdown"].startswith("# PaperForge 参考文献规范化结果")
    json.dumps(report, ensure_ascii=False)


def test_references_reports_missing_fields_and_does_not_corrupt_urls():
    bad = "\n".join([
        "这是一条过短的文献",
        "张三. 只有题名和作者.",
        "Smith, J., & Li, Y. Rural e-commerce in China. Journal of Rural Studies, 2022, 12(2): 45-60.",
        "国家统计局. 统计公报. https://www.stats.gov.cn/gaikuang.",
    ])
    report = analyze_references(bad)
    entries = report["entries"]
    assert report["stats"]["total"] == 4
    assert report["stats"]["missingYearCount"] >= 1
    assert report["stats"]["missingSourceCount"] >= 1
    assert entries[2]["authors"] == "Smith, J., & Li, Y"
    assert entries[2]["title"] == "Rural e-commerce in China"
    assert entries[2]["typeMarker"] == "[J]"
    assert "Journal of Rural Studies" in entries[2]["normalized"]
    assert "https: //" not in entries[3]["normalized"]
    assert entries[0]["issues"] and entries[0]["issues"][0]["code"] == "too_short"
    assert any(i["code"] == "missing_source" for i in entries[1]["issues"])


def test_references_extracts_from_docx_and_exports_docx():
    doc = Document()
    doc.add_heading("县域电商研究", level=0)
    doc.add_paragraph("摘要：本文研究县域电商。")
    doc.add_paragraph("第一章 绪论")
    doc.add_paragraph("正文提到已有研究[1]。")
    doc.add_heading("参考文献", level=1)
    doc.add_paragraph("[1] 张伟. 县域电商研究[J]. 商业经济研究, 2023(8): 10-15.")
    doc.add_paragraph("[2] 李华. 农村电商研究[M]. 北京: 科学出版社, 2022.")
    doc.add_heading("致谢", level=1)
    doc.add_paragraph("感谢导师。")
    buf = io.BytesIO()
    doc.save(buf)
    extracted = extract_references_from_document(buf.getvalue(), "论文.docx")
    assert "[1] 张伟." in extracted and "[2] 李华." in extracted
    assert "感谢导师" not in extracted
    report = analyze_references(extracted)
    assert report["stats"]["total"] == 2
    assert report["stats"]["normalizedCount"] == 2
    out = render_references_docx(report)
    assert out[:2] == b"PK"
    parsed = Document(io.BytesIO(out))
    all_text = "\n".join(p.text for p in parsed.paragraphs)
    assert "参考文献规范化清单" in all_text
    assert "[1] 张伟. 县域电商研究[J]. 商业经济研究, 2023(8): 10-15." in all_text
    assert "参考文献工坊" in all_text


def test_references_api_public_text_file_markdown_docx_and_errors(bundles):
    b = bundles(subdir="refs")

    async def scenario():
        async with api_client(b.app) as client:
            # JSON 文本接口（公开、无需登录）
            r = await client.post("/api/tools/references", json={"text": SAMPLE})
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["stats"]["total"] == 7
            assert body["source"]["mode"] == "text"
            assert body["entries"][1]["typeMarker"] == "[J]"
            assert body["stats"]["duplicateCount"] == 1

            # Markdown / Word 导出
            r = await client.post("/api/tools/references", json={"text": SAMPLE, "format": "md"})
            assert r.status_code == 200 and r.headers["content-type"].startswith("text/markdown")
            assert "paperforge-references.md" in r.headers["content-disposition"]
            assert r.text.startswith("# PaperForge 参考文献规范化结果")
            r = await client.post("/api/tools/references", json={"text": SAMPLE, "format": "docx"})
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.wordprocessingml.document")
            assert "paperforge-references.docx" in r.headers["content-disposition"]
            doc = Document(io.BytesIO(r.content))
            assert "参考文献规范化清单" in "\n".join(p.text for p in doc.paragraphs)

            # 上传论文文件：自动抽取参考文献章节
            paper = Document()
            paper.add_paragraph("摘要：县域电商研究。")
            paper.add_paragraph("参考文献")
            paper.add_paragraph("[1] 张伟. 县域电商研究[J]. 商业经济研究, 2023(8): 10-15.")
            paper.add_paragraph("[2] 王明. 农村电商研究. 农业经济问题, 2022(3): 20-25.")
            pb = io.BytesIO()
            paper.save(pb)
            r = await client.post(
                "/api/tools/references/upload",
                files={"file": ("我的论文.docx", pb.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 200, r.text
            up = r.json()
            assert up["stats"]["total"] == 2
            assert up["source"]["mode"] == "file" and up["source"]["fileName"].endswith(".docx")
            assert "我的论文" not in up["source"]["fileName"]  # 脱敏
            assert up["entries"][1]["typeMarker"] == "[J]"

            # 表单 text + docx 下载
            r = await client.post(
                "/api/tools/references/upload",
                files={"text": (None, SAMPLE), "format": (None, "docx")},
            )
            assert r.status_code == 200 and r.content[:2] == b"PK"

            # 错误分支
            r = await client.post("/api/tools/references", json={"text": "   "})
            assert r.status_code == 400 and r.json()["code"] == "text_required"
            r = await client.post("/api/tools/references/upload", files={"other": (None, "1")})
            assert r.status_code == 400 and r.json()["code"] == "file_required"
            r = await client.post("/api/tools/references", json={"text": "x" * 200_001})
            assert r.status_code == 413 and r.json()["code"] == "text_too_long"
            r = await client.post(
                "/api/tools/references/upload",
                files={"file": ("bad.exe", b"MZ", "application/octet-stream")},
            )
            assert r.status_code == 400 and r.json()["code"] == "document_parse_error"
            # 公开接口不建任务、无需登录
            r = await client.get("/api/tasks")
            assert r.status_code == 401

    run_async(scenario())


def test_references_cli_text_and_file(tmp_path):
    json_out = tmp_path / "refs.json"
    docx_out = tmp_path / "refs.docx"
    md_out = tmp_path / "refs.md"
    rc = cli_main(["refs", "--text", SAMPLE, "--json", str(json_out), "--docx", str(docx_out), "--md", str(md_out), "--no-disclaimer"])
    assert rc == 0
    assert json.loads(json_out.read_text(encoding="utf-8"))["stats"]["total"] == 7
    assert docx_out.read_bytes()[:2] == b"PK"
    assert md_out.read_text(encoding="utf-8").startswith("# PaperForge 参考文献规范化结果")
    refs_txt = tmp_path / "refs.txt"
    refs_txt.write_text(SAMPLE, encoding="utf-8")
    json_out2 = tmp_path / "refs2.json"
    rc = cli_main(["refs", str(refs_txt), "--json", str(json_out2), "--no-disclaimer"])
    assert rc == 0
    assert json.loads(json_out2.read_text(encoding="utf-8"))["stats"]["normalizedCount"] == 7
