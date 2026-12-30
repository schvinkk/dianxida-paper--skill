"""Web 工作台契约测试：守住「Home 上传可按版本闭环」「报告 Word 导出」「排版预检」三条主链路。

这些断言直接检查随包交付的前端源码，防止打包/重构时把关键请求字段或可用性开关改丢。
"""
from __future__ import annotations

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "paperforge" / "web"


def _read(rel: str) -> str:
    return (WEB / rel).read_text(encoding="utf-8")


def test_index_uses_relative_assets_and_no_external_cdn():
    html = _read("index.html")
    assert "./assets/styles.css" in html
    assert "./assets/js/app.js" in html
    # SVG 命名空间 xmlns 是标识符；禁止的是外部脚本/样式/字体等资源引用
    assert not re.search(r'(?:src|href)\s*=\s*["\']https?://', html), "工作台不应依赖外部 CDN（离线/子路径部署可用）"
    assert 'name="theme-color"' in html and "rel=\"icon\"" in html


def test_home_upload_sends_tier_and_gates_premium_items():
    home = _read("js/pages/home.js")
    # 上传时显式携带 tier，修复旧版默认选 paperpass 却未传 tier 导致 422 tier_not_allowed 的问题
    assert "fd.append('tier', tier)" in home
    assert "let tier = 'standard'" in home
    # paperpass 属于高级版；高级版未开售时禁用勾选并给出版本提示
    assert "paperpass" in home and "高级版" in home
    assert "disabled" in home and "premiumLive" in home
    # 默认不入自建库，必须由用户主动勾选
    assert "addToLibrary" in home and "不入库" in home
    # 三段式工作台与完整提交链路
    for token in ("upload-card", "home-tiers", "home-submit", "/api/check/upload", "quote"):
        assert token in home, f"home.js 缺少 {token}"


def test_report_page_prioritizes_editable_word_and_has_focus_filters():
    report = _read("js/pages/report.js")
    assert "report/download" in report and "docx" in report
    for fmt in ("pdf", "html", "md", "json"):
        assert fmt in report
    assert "focus-only" in report, "报告页应支持只看需要复核的片段 / 高风险段落"
    assert "aigc" in report and "sources" in report
    assert "disclaimer" in report or "免责声明" in report


def test_format_wizard_supports_profile_parse_preflight_and_word_output():
    fmt = _read("js/pages/format.js")
    for token in (
        "/api/format/profile/parse",
        "/api/format/profiles",
        "/api/format",
        "fd.append('dryRun', 'true')",
        "profileJson",
        "docx",
    ):
        assert token in fmt, f"format.js 缺少 {token}"
    assert "paperDiagram" in fmt and "三线表" in fmt


def test_preflight_is_wired_as_public_entry_across_web():
    app_js = _read("js/app.js")
    layout = _read("js/layout.js")
    home = _read("js/pages/home.js")
    pf = _read("js/pages/preflight.js")
    css = _read("styles.css")
    assert "renderPreflight" in app_js and "case 'preflight'" in app_js
    assert "#/preflight" in layout and "论文体检" in layout and "体检" in layout
    assert "#/preflight" in home and "免费论文体检" in home
    # 论文体检为公开接口，页面不应在提交时强制登录
    assert "/api/preflight/upload" in pf and "auth: false" in pf
    for token in ("pf-dropzone", "pf-file", "pf-submit", "pf-score-ring", "pf-action-list"):
        assert token in pf, f"preflight.js 缺少 {token}"
    assert ".pf-score-panel" in css and ".pf-action-list" in css
