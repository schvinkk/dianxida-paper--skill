"""Word 报告导出、上传安全加固与 AIGC 2.0 特征测试。"""
from __future__ import annotations

import io
import zipfile

import pytest
from docx import Document

from paperforge.aigc import AIGC_ENGINE_VERSION, detect_heuristic
from paperforge.report import render_check_docx, summarize_result
from paperforge.text import DocumentParseError, parse_document


def _check_full() -> dict:
    aigc = detect_heuristic(
        "综上所述，数字化转型不仅提升了企业运营效率，而且推动了组织结构优化。"
        "首先，数据要素赋能业务流程再造；其次，人工智能技术促进决策科学化；"
        "最后，组织文化变革保障了转型持续推进。"
    )
    aigc["status"] = "ok"
    return {
        "version": 1,
        "kind": "check",
        "taskId": "task-docx-001",
        "generatedAt": "2026-12-29T10:00:00+08:00",
        "paperpass": {
            "status": "ok",
            "provider": "paperpass_mock",
            "providerModeLabel": "演示模式（非真实 PaperPass）",
            "similarity": 12.5,
            "citationRate": 8.2,
            "note": "演示数据",
            "sources": [{"title": "示例来源 A", "sourceType": "web", "similarity": 12.5, "matchedChars": 32}],
            "fragments": [
                {
                    "sourceTitle": "示例来源 A",
                    "excerpt": "本文研究数据要素对县域电商的影响机制与路径。",
                    "matchStart": 4,
                    "matchEnd": 16,
                    "matchedChars": 12,
                    "similarity": 12.5,
                }
            ],
        },
        "academic": {"status": "not_selected"},
        "private": {"status": "not_selected"},
        "aigc": aigc,
        "disclaimers": ["示例声明"],
    }


def _docx_text(data: bytes) -> str:
    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.extend(cell.text for cell in row.cells)
    return "\n".join(parts)


def test_render_check_docx_check_report_and_highlight():
    full = _check_full()
    task = {
        "id": "task-docx-001",
        "kind": "check",
        "file_name_masked": "论***.docx",
        "word_count": 12345,
        "check_types": ["paperpass", "aigc"],
    }
    data = render_check_docx(task, full)
    assert data[:2] == b"PK" and len(data) > 15000
    doc = Document(io.BytesIO(data))
    text = _docx_text(data)
    assert "PaperForge 论文工坊 · 论文检测报告" in text
    assert "论文检测报告" in text and "12.5%" in text and "示例来源 A" in text
    assert "可解释信号" in text and "Burstiness" in text
    assert "声明与使用边界" in text and "示例声明" in text
    assert "本报告为提交前自查参考" in text
    assert doc.core_properties.title.startswith("PaperForge 论文工坊")
    # 命中片段以高亮 run 呈现，而不是纯文本
    highlighted = [
        run
        for p in doc.paragraphs
        for run in p.runs
        if run.font.highlight_color is not None
    ]
    assert highlighted and any("数据要素对县域电商" in r.text for r in highlighted)
    # 表格存在且包含指标摘要与来源列表
    assert len(doc.tables) >= 3
    # 生成不依赖外部字体/模板，重复生成可复现结构
    assert _docx_text(render_check_docx(task, full)) == text


def test_render_check_docx_batch_reports():
    horizontal = {
        "kind": "library_batch",
        "mode": "horizontal",
        "generatedAt": "2026-12-29T10:00:00+08:00",
        "result": {
            "documentCount": 2,
            "pairCount": 1,
            "byDoc": [
                {"title": "论文 A", "maxSimilarity": 80.0, "averageSimilarity": 80.0, "topMatchTitle": "论文 B"},
                {"title": "论文 B", "maxSimilarity": 80.0, "averageSimilarity": 80.0, "topMatchTitle": "论文 A"},
            ],
            "pairs": [
                {
                    "docATitle": "论文 A",
                    "docBTitle": "论文 B",
                    "similarity": 80.0,
                    "fragments": [
                        {"sourceTitle": "论文 B", "excerpt": "重复片段测试内容", "matchStart": 0, "matchEnd": 4, "matchedChars": 4}
                    ],
                }
            ],
        },
    }
    data = render_check_docx({"id": "batch-h", "kind": "library_batch", "mode": "horizontal"}, horizontal)
    text = _docx_text(data)
    assert "自建库批量互查报告" in text and "横向互查" in text and "论文 A" in text and "80.0%" in text

    vertical = {
        "kind": "library_batch",
        "mode": "vertical",
        "generatedAt": "2026-12-29T10:00:00+08:00",
        "documents": [
            {
                "docId": "doc-1",
                "title": "2026 届论文",
                "library": {
                    "similarity": 55.0,
                    "note": "纵向查重",
                    "fragments": [
                        {"sourceTitle": "往届论文", "excerpt": "纵向命中片段内容示例", "matchStart": 0, "matchEnd": 6, "matchedChars": 6}
                    ],
                },
            }
        ],
    }
    text_v = _docx_text(render_check_docx({"id": "batch-v", "kind": "library_batch", "mode": "vertical"}, vertical))
    assert "纵向查重" in text_v and "2026 届论文" in text_v and "55.0%" in text_v and "纵向命中片段" in text_v
    # 摘要函数兼容 Word 导出输入
    assert summarize_result("library_batch", horizontal)["pairCount"] == 1


def test_aigc_v2_metrics_and_new_signals():
    human = "我昨天去了趟菜市场，买了些青菜和豆腐。回家路上遇到老同学，我们聊了半小时近况，还约好周末一起爬山。"
    ai = (
        "综上所述，数字化转型不仅提升了企业运营效率，而且推动了组织结构优化。"
        "首先，数据要素赋能业务流程再造；其次，人工智能技术促进决策科学化；最后，组织文化变革保障了转型持续推进。"
    )
    h = detect_heuristic(human)
    a = detect_heuristic(ai)
    assert h["engineVersion"] == AIGC_ENGINE_VERSION == "aigc-heuristic-2.0"
    assert a["score"] > h["score"]
    metrics = a["metrics"]
    for key in (
        "burstiness",
        "longSentenceRatio",
        "lexicalDiversity",
        "paragraphLengthCV",
        "connectorCount",
        "connectorDensityPer100",
        "figureTableRefs",
        "citationMarkers",
    ):
        assert key in metrics
    assert metrics["connectorCount"] >= 5
    keys = {s["key"] for s in a["signals"]}
    assert {"connector_density", "burstiness", "lexical_diversity", "paragraph_uniformity"} <= keys
    # 大量引用/图表/第一人称证据应显著降低疑似度
    evidenced = (
        "本文基于 2024 年 3 月至 6 月对滇西 3 个县 217 户电商商户的问卷调研（问卷有效回收率 91.2%）。"
        "表 2 显示，接入冷链物流的商户平均物流损耗率由 8.6% 降至 4.1%（p<0.05，见图 3）。"
        "我们访谈了 18 位合作社负责人，发现融资约束是主要障碍（参见张明，2023；DOI: 10.1234/abcd.2024.01）[1][2]。"
    )
    e = detect_heuristic(evidenced)
    assert e["metrics"]["figureTableRefs"] >= 2
    assert e["metrics"]["citationMarkers"] >= 2
    assert e["metrics"]["evidenceHits"] >= 4
    assert e["score"] <= h["score"] + 8


def _make_zip(entries: dict[str, bytes], *, compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=compression) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_upload_security_magic_utf16_binary_and_zip_bomb():
    # UTF-16 BOM 文本可解析；二进制/含 NUL 伪装文本被拒
    content = "摘要：本文研究数据要素对县域电商的影响机制与路径。"
    parsed = parse_document(b"\xff\xfe" + content.encode("utf-16-le"), "utf16.txt")
    assert "数据要素" in parsed.text
    with pytest.raises(DocumentParseError) as ei:
        parse_document(b"hello\x00\x01world binary payload here" * 4, "fake.txt")
    assert "二进制" in str(ei.value)

    # 缺少 OOXML 必要结构（伪装 docx）
    fake_docx = _make_zip({"word/document.xml": b"<w:document xmlns:w='x'/>"})
    with pytest.raises(DocumentParseError) as ei2:
        parse_document(fake_docx, "fake.docx")
    assert "正文结构" in str(ei2.value)

    # 条目数超限
    many = {"[Content_Types].xml": b"<Types/>", "word/document.xml": b"<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:body><w:p><w:r><w:t>hello world</w:t></w:r></w:p></w:body></w:document>"}
    for i in range(520):
        many[f"word/extra_{i}.xml"] = b"<x/>"
    with pytest.raises(DocumentParseError) as ei3:
        parse_document(_make_zip(many), "many.docx")
    assert "条目过多" in str(ei3.value)

    # 高压缩比大条目（压缩炸弹）
    bomb = {
        "[Content_Types].xml": b"<Types/>",
        "word/document.xml": b"<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:body><w:p><w:r><w:t>hello world</w:t></w:r></w:p></w:body></w:document>",
        "word/huge.bin": b"\x00" * (9 * 1024 * 1024),
    }
    with pytest.raises(DocumentParseError) as ei4:
        parse_document(_make_zip(bomb), "bomb.docx")
    assert "压缩炸弹" in str(ei4.value)

    # 损坏/伪造 PDF
    with pytest.raises(DocumentParseError):
        parse_document(b"%PDF-1.7\nthis is not a real pdf", "broken.pdf")
    # 合法 docx 仍可解析
    doc = Document()
    doc.add_paragraph("正常论文标题")
    doc.add_paragraph("本文研究数据要素对县域电商高质量发展的影响机制与路径。" * 2)
    buf = io.BytesIO()
    doc.save(buf)
    ok = parse_document(buf.getvalue(), "ok.docx")
    assert ok.source_format == "docx" and ok.word_count > 10