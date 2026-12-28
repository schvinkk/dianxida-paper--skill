"""CLI 多形态离线测试：check / library check / rewrite / format / profile / report。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from docx import Document

REPO = Path(__file__).resolve().parents[1]
SAMPLE = (
    "随着数字经济的快速发展，县域电商逐渐成为推动乡村振兴的重要力量。"
    "本文以滇西地区为例，分析数据要素对电商高质量发展的影响机制，并提出针对性的对策建议。"
    "研究采用案例分析与问卷调查相结合的方法，选取三个县域电商示范县开展实地调研。"
    "结果表明，数据要素能够降低交易成本、优化资源配置并提升供应链协同效率。"
    "因此，应加强数字基础设施建设、完善数据治理规则并培养数字人才。"
)


def _run(*args: str, cwd: Path | None = None, timeout: int = 90) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(REPO) + (os.pathsep + existing if existing else "")
    return subprocess.run(
        [sys.executable, "-m", "paperforge", *args],
        cwd=str(cwd or REPO),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )


def _write_docx(path: Path, *, title: str = "摘要", body: str = SAMPLE) -> None:
    doc = Document()
    doc.add_heading(title, level=1)
    doc.add_paragraph(body)
    doc.add_heading("第一章 绪论", level=1)
    doc.add_paragraph("本文研究数据要素对县域电商的影响机制，采用案例分析与问卷调查相结合的方法。")
    doc.save(str(path))


def test_cli_version_doctor_and_profiles():
    r = _run("--version")
    assert r.returncode == 0 and "PaperForge" in r.stdout
    r = _run("doctor")
    assert r.returncode == 0 and "依赖" in r.stdout
    r = _run("profile", "list", "--json-stdout")
    assert r.returncode == 0
    rows = json.loads(r.stdout)
    assert {x["id"] for x in rows} >= {"dxat", "generic"}
    r = _run("profile", "show", "dxat")
    assert r.returncode == 0 and json.loads(r.stdout)["id"] == "dxat"
    r = _run("profile", "validate", '{"name":"测试规则"}')
    assert r.returncode == 0 and "规则有效" in r.stdout


def test_cli_check_multi_engine_reports(tmp_path: Path):
    paper = tmp_path / "论文.txt"
    paper.write_text(SAMPLE, encoding="utf-8")
    lib = tmp_path / "往届库.txt"
    lib.write_text(SAMPLE[:120], encoding="utf-8")
    out_dir = tmp_path / "out"
    r = _run(
        "check", str(paper),
        "--types", "paperpass,aigc,private",
        "--library-file", str(lib),
        "--out-dir", str(out_dir),
    )
    assert r.returncode == 0, r.stderr
    assert "检测结果" in r.stdout and "综合风险" in r.stdout
    files = sorted(p.name for p in out_dir.iterdir())
    assert any(n.endswith(".html") for n in files)
    assert any(n.endswith(".md") for n in files)
    assert any(n.endswith(".pdf") for n in files)
    assert any(n.endswith(".docx") for n in files)
    assert any(n.endswith(".json") for n in files)
    pdf = next(p for p in out_dir.iterdir() if p.suffix == ".pdf")
    assert pdf.read_bytes().startswith(b"%PDF")
    docx_report = next(p for p in out_dir.iterdir() if p.suffix == ".docx" and "报告" in p.name)
    assert docx_report.read_bytes()[:2] == b"PK"
    assert any("论文检测报告" in p.text for p in Document(str(docx_report)).paragraphs)
    data = json.loads(next(p for p in out_dir.iterdir() if p.suffix == ".json").read_text(encoding="utf-8"))
    assert data["kind"] == "check" and data["checkTypes"] == ["paperpass", "private", "aigc"]
    assert data["private"]["status"] == "ok" and data["private"]["similarity"] > 20
    assert data["paperpass"]["providerMode"] == "mock"
    assert data["summary"]["overallLevel"] in ("low", "medium", "high")
    assert "warning" not in data.get("summary", {})


def test_cli_check_text_stdout_json_and_no_library(tmp_path: Path):
    r = _run("check", "--text", SAMPLE, "--types", "private,aigc", "--json-stdout")
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    assert data["private"]["status"] == "ok" and data["private"]["similarity"] == 0.0
    assert data["aigc"]["status"] == "ok"
    assert data["paperpass"]["status"] == "not_selected"
    assert data["academic"]["status"] == "not_selected"
    assert any("自建库为空" in w for w in data.get("warnings", []))


def test_cli_library_vertical_and_horizontal(tmp_path: Path):
    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"
    c = tmp_path / "c.txt"
    a.write_text(SAMPLE, encoding="utf-8")
    b.write_text(SAMPLE[:150], encoding="utf-8")
    c.write_text("完全不同的主题：本章讨论天文学中的恒星演化与星系结构，不涉及电商或乡村。", encoding="utf-8")
    out_v = tmp_path / "vertical.json"
    r = _run("library", "check", "--mode", "vertical", "--file", str(a), "--library-dir", str(tmp_path), "--json", str(out_v))
    assert r.returncode == 0, r.stderr
    assert "纵向查重结果" in r.stdout
    data = json.loads(out_v.read_text(encoding="utf-8"))
    assert data["mode"] == "vertical" and data["libraryDocCount"] >= 2
    assert data["documents"][0]["library"]["similarity"] > 20
    out_h = tmp_path / "horizontal.json"
    r = _run("library", "check", "--mode", "horizontal", "--file", str(a), "--file", str(b), "--file", str(c), "--json", str(out_h))
    assert r.returncode == 0, r.stderr
    data = json.loads(out_h.read_text(encoding="utf-8"))
    assert data["mode"] == "horizontal" and data["documentCount"] == 3
    pairs = data["result"]["pairs"]
    assert pairs and pairs[0]["similarity"] > 50
    # 横向互查少于 2 篇应拒绝
    r = _run("library", "check", "--mode", "horizontal", "--file", str(a))
    assert r.returncode == 2 and "至少需要 2 篇" in r.stderr


def test_cli_rewrite_text_and_docx(tmp_path: Path):
    src = "综上所述，数据要素显著提升县域电商效率，因此具有非常重要的现实意义。2024年样本企业营收增长12.5%[1]。"
    r = _run("rewrite", "--text", src, "--mode", "deep")
    assert r.returncode == 0, r.stderr
    out = r.stdout.strip()
    assert out and out != src
    assert "2024" in out and "12.5%" in out and "[1]" in out
    out_txt = tmp_path / "rewritten.txt"
    rw_report = tmp_path / "rw.json"
    r = _run("rewrite", "--text", src, "--mode", "light", "-o", str(out_txt), "--report-json", str(rw_report))
    assert r.returncode == 0 and out_txt.read_text(encoding="utf-8").strip()
    assert json.loads(rw_report.read_text(encoding="utf-8"))["stats"]["charsBefore"] == len(src)

    docx_in = tmp_path / "论文.docx"
    doc = Document()
    doc.add_heading("摘要", level=1)
    doc.add_paragraph("综上所述，数据要素显著提升县域电商效率，因此具有非常重要的现实意义。2024年增长12.5%[1]。")
    doc.add_paragraph("表 1 样本统计")
    doc.save(str(docx_in))
    docx_out = tmp_path / "改写后.docx"
    r = _run("rewrite", str(docx_in), "--mode", "deep", "-o", str(docx_out))
    assert r.returncode == 0, r.stderr
    assert docx_out.exists() and docx_out.stat().st_size > 1000
    out_doc = Document(str(docx_out))
    text = "\n".join(p.text for p in out_doc.paragraphs)
    assert "2024" in text and "12.5%" in text and "[1]" in text
    assert "表 1 样本统计" in text  # 题注不参与改写
    assert "综上所述" not in text


def test_cli_format_dry_run_generate_and_content_integrity(tmp_path: Path):
    docx_in = tmp_path / "毕业论文.docx"
    _write_docx(docx_in)
    dry = tmp_path / "dry.json"
    r = _run("format", str(docx_in), "--profile", "dxat", "--dry-run", "--report-json", str(dry))
    assert r.returncode == 0, r.stderr
    assert "排版预检报告" in r.stdout and "未写入输出文件" in r.stdout
    dry_data = json.loads(dry.read_text(encoding="utf-8"))
    assert dry_data["dryRun"] is True and dry_data["profile"]["id"] == "dxat"
    assert dry_data["checks"] and all("passed" in c for c in dry_data["checks"])

    out_docx = tmp_path / "排版后.docx"
    rep = tmp_path / "fmt.json"
    r = _run(
        "format", str(docx_in), "--profile", "dxat", "-o", str(out_docx),
        "--meta", "姓名=张三", "--meta", "学号=20260001", "--report-json", str(rep),
    )
    assert r.returncode == 0, r.stderr
    assert out_docx.exists() and out_docx.stat().st_size > 5000
    report = json.loads(rep.read_text(encoding="utf-8"))
    assert report["success"] is True
    assert report["integrity"]["preserved"] is True
    content = next(c for c in report["checks"] if c["id"] == "content_integrity")
    assert content["passed"] is True
    out_doc = Document(str(out_docx))
    text = "\n".join(p.text for p in out_doc.paragraphs)
    assert "本文研究数据要素对县域电商的影响机制" in text  # 原文内容保留
    assert "目  录" in text or "目录" in text


def test_cli_profile_parse_and_report_render(tmp_path: Path):
    req = tmp_path / "学校要求.docx"
    doc = Document()
    for line in [
        "滇西应用技术大学毕业论文格式要求",
        "纸张采用 A4，上边距 2.5 cm，下边距 2.5 cm，左边距 3.0 cm，右边距 2.5 cm。",
        "正文使用宋体 小四，行距 1.5 倍。",
        "一级标题使用黑体 三号，居中。",
    ]:
        doc.add_paragraph(line)
    doc.save(str(req))
    out_profile = tmp_path / "profile.json"
    r = _run("profile", "parse-requirements", str(req), "-o", str(out_profile))
    assert r.returncode == 0, r.stderr
    prof = json.loads(out_profile.read_text(encoding="utf-8"))
    assert prof["id"] == "custom" and prof["school"] == "滇西应用技术大学"
    r = _run("profile", "validate", str(out_profile))
    assert r.returncode == 0 and "规则有效" in r.stdout

    # report 子命令：从已保存 JSON 再渲染 PDF/HTML
    paper = tmp_path / "p.txt"
    paper.write_text(SAMPLE, encoding="utf-8")
    result_json = tmp_path / "result.json"
    r = _run("check", str(paper), "--types", "aigc", "--json", str(result_json))
    assert r.returncode == 0, r.stderr
    html = tmp_path / "re.html"
    pdf = tmp_path / "re.pdf"
    docx_out = tmp_path / "re.docx"
    r = _run("report", "--result", str(result_json), "--html", str(html), "--pdf", str(pdf), "--docx", str(docx_out))
    assert r.returncode == 0, r.stderr
    assert "AIGC" in html.read_text(encoding="utf-8")
    assert pdf.read_bytes().startswith(b"%PDF")
    assert docx_out.read_bytes()[:2] == b"PK"
    assert "论文检测报告" in "\n".join(p.text for p in Document(str(docx_out)).paragraphs)


@pytest.mark.parametrize("bad", ["missing.txt"])
def test_cli_check_missing_file(tmp_path: Path, bad: str):
    r = _run("check", str(tmp_path / bad))
    assert r.returncode != 0 and "不存在" in r.stderr