"""文档契约测试：OpenAPI 快照、版本号与 SDK 资产保持一致。"""
from __future__ import annotations

import json
import re
from pathlib import Path

from paperforge import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_openapi_snapshot_matches_runtime_app(bundles):
    b = bundles(subdir="openapi")
    runtime = b.app.openapi()
    snapshot = json.loads((ROOT / "docs" / "openapi.json").read_text(encoding="utf-8"))
    assert snapshot == runtime, "docs/openapi.json 已过期：请重新生成并与 FastAPI 运行时保持一致"
    assert snapshot["info"]["version"] == __version__
    # 核心契约路由存在
    for path in (
        "/api/health",
        "/api/pricing",
        "/api/privacy",
        "/api/preflight/upload",
        "/api/tools/references",
        "/api/tools/references/upload",
        "/api/check/upload",
        "/api/check/{task_id}/pay",
        "/api/check/{task_id}/report",
        "/api/check/{task_id}/report/download",
        "/api/library/{library_id}/import",
        "/api/library/check",
        "/api/rewrite/docx",
        "/api/format",
        "/api/admin/pricing",
    ):
        assert path in snapshot["paths"], f"OpenAPI 缺少核心路由 {path}"
    # 所有 operationId 必须唯一，保证 SDK 代码生成可用
    op_ids: list[str] = []
    for path_item in snapshot["paths"].values():
        for method, op in path_item.items():
            if method.lower() in {"get", "post", "put", "patch", "delete"} and isinstance(op, dict):
                op_ids.append(op.get("operationId", ""))
    assert all(op_ids) and len(op_ids) == len(set(op_ids)), "OpenAPI operationId 存在重复或缺失"
    # 报告下载路由存在 format 参数，API 文档声明支持 docx
    dl = snapshot["paths"]["/api/check/{task_id}/report/download"]["get"]
    fmt_param = [p for p in dl.get("parameters", []) if p.get("name") == "format"][0]
    assert fmt_param["schema"]["default"] == "html"
    api_doc = (ROOT / "docs" / "API.md").read_text(encoding="utf-8")
    assert "docx" in api_doc and "html / md / pdf / docx / json" in api_doc


def test_version_and_sdk_assets_in_sync():
    assert __version__ == "2.0.0"
    sdk_js = (ROOT / "sdk" / "paperforge-api.js").read_text(encoding="utf-8")
    m = re.search(r"const VERSION = '([^']+)'", sdk_js)
    assert m and m.group(1) == __version__
    pkg = json.loads((ROOT / "sdk" / "package.json").read_text(encoding="utf-8"))
    assert pkg["version"] == __version__ and pkg["types"] == "paperforge-api.d.ts"
    dts = (ROOT / "sdk" / "paperforge-api.d.ts").read_text(encoding="utf-8")
    for token in ("downloadReport", "ReportFormat", "UploadCheckResponse", "RewriteDocxResponse", "PaperForgeError", "PreflightReport", "preflight", "preflightReportDocx", "formatReferences", "referencesFromFile", "ReferencesReport"):
        assert token in dts
    # README/SDK 文档提及 Word 报告与类型声明
    assert "paperforge-api.d.ts" in (ROOT / "sdk" / "README.md").read_text(encoding="utf-8")
    assert "html / md / pdf / docx / json" in (ROOT / "docs" / "API.md").read_text(encoding="utf-8")