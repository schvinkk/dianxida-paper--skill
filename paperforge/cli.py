"""PaperForge 论文工坊命令行工具（离线可用）。

子命令覆盖：
- serve / doctor / version
- check：论文多引擎检测（PaperPass 演示或真实上游 / 公开学术源 / 自建库 / AIGC）
- preflight：免费论文体检（结构 / 引用 / 行文 / 占位符，本地离线）
- library check：自建库纵向查重与横向互查（离线本地文件，不依赖数据库）
- rewrite：文本 / Word 辅助改写（保留数字、引用与专有名词）
- format：学校规则排版（内置 dxat / generic 或自定义规则 JSON）
- profile：规则列表、查看、校验、从学校要求 Word 解析规则
- report：将已保存的检测 JSON 渲染为 HTML / Markdown / PDF
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from . import __product_name__, __version__
from .academic import AcademicSourcesClient
from .aigc import build_external_from_env, run_aigc
from .formatting.formatter import FormatError, format_docx
from .profile import get_builtin_profile, list_builtin_profiles, load_profile, normalize_profile, parse_requirements_docx
from .providers.paperpass import PaperPassError, build_paperpass_provider
from .report import build_batch_summary, build_check_summary, render_check_docx, render_check_html, render_check_md, render_check_pdf
from .preflight import preflight_document
from .preflight_docx import render_preflight_docx
from .references import analyze_references, extract_references_from_document
from .references_docx import render_references_docx
from .rewrite import RewriteError, rewrite_docx, rewrite_text
from .similarity import SimilarityEngine, SourceDocument
from .text import DocumentParseError, mask_filename, parse_document

CHECK_ORDER = ("paperpass", "academic", "private", "aigc")
CHECK_LABELS = {
    "paperpass": "PaperPass 公共库",
    "academic": "公开学术源预检",
    "private": "自建库互查",
    "aigc": "AIGC 疑似度预检",
}


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _eprint(msg: str) -> None:
    print(msg, file=sys.stderr)


def _read_json_file(path: str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json_file(path: str, payload: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_bytes(path: str, data: bytes) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def _stem(title: str, fallback: str = "文档") -> str:
    name = (title or "").strip() or fallback
    return name[:80]


def _parse_document_file(path: str | Path):
    p = Path(path)
    if not p.is_file():
        raise DocumentParseError(f"文件不存在：{p}")
    data = p.read_bytes()
    return parse_document(data, p.name)


def _parse_input_bytes(file_arg: str | None, text_arg: str | None) -> tuple[bytes, str, Any]:
    if file_arg and text_arg is not None:
        raise DocumentParseError("--file 与 --text 只能二选一")
    if file_arg:
        p = Path(file_arg)
        if not p.is_file():
            raise DocumentParseError(f"文件不存在：{p}")
        data = p.read_bytes()
        return data, p.name, parse_document(data, p.name)
    if text_arg is not None:
        if not text_arg.strip():
            raise DocumentParseError("输入文本为空")
        data = text_arg.encode("utf-8")
        parsed = parse_document(data, "文本输入.txt")
        return data, "文本输入.txt", parsed
    raise DocumentParseError("请提供 --file 或 --text")


def _load_library_sources(paths: Iterable[str], dirs: Iterable[str], max_docs: int = 500) -> tuple[list[SourceDocument], list[str]]:
    files: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_file():
            files.append(p)
        else:
            _eprint(f"[警告] 自建库文件不存在，已跳过：{p}")
    for raw in dirs:
        d = Path(raw)
        if not d.is_dir():
            _eprint(f"[警告] 自建库目录不存在，已跳过：{d}")
            continue
        for p in sorted(d.rglob("*")):
            if p.is_file() and p.suffix.lower() in (".docx", ".pdf", ".txt", ".md", ".markdown"):
                files.append(p)
    sources: list[SourceDocument] = []
    warnings: list[str] = []
    seen_hash: set[str] = set()
    import hashlib

    for p in files:
        if len(sources) >= max_docs:
            warnings.append(f"自建库文档超过 {max_docs} 篇，超出部分已忽略")
            break
        try:
            parsed = _parse_document_file(p)
        except Exception as exc:
            warnings.append(f"自建库文档解析失败已跳过：{p.name}（{exc}）")
            continue
        digest = hashlib.sha256(parsed.text.encode("utf-8", errors="ignore")).hexdigest()
        if digest in seen_hash:
            continue
        seen_hash.add(digest)
        title = (parsed.title_hint or "").strip() or _stem(p.stem, p.stem)
        sources.append(SourceDocument(id=f"lib-{len(sources) + 1}", title=title, text=parsed.text, source_type="library", extra={"fileName": p.name}))
    return sources, warnings


# ---------------------------------------------------------------------------
# check
# ---------------------------------------------------------------------------
def _run_check(args: argparse.Namespace) -> int:
    _, filename, parsed = _parse_input_bytes(args.file, args.text)
    types = [t.strip().lower() for t in (args.types or "paperpass,aigc").split(",") if t.strip()]
    for t in types:
        if t not in CHECK_ORDER:
            _eprint(f"不支持的检测类型：{t}（可选：{', '.join(CHECK_ORDER)}）")
            return 2
    selected = [t for t in CHECK_ORDER if t in types]

    warnings_extra: list[str] = []
    library_sources: list[SourceDocument] = []
    if "private" in selected:
        library_sources, lib_warn = _load_library_sources(args.library_file or [], args.library_dir or [])
        warnings_extra.extend(lib_warn)
        if not library_sources:
            warnings_extra.append("自建库为空：private 检测项将返回 0% 并附说明")
    elif args.library_file or args.library_dir:
        library_sources, lib_warn = _load_library_sources(args.library_file or [], args.library_dir or [])
        warnings_extra.extend(lib_warn)

    components: dict[str, dict] = {k: {"status": "not_selected"} for k in CHECK_ORDER}

    if "paperpass" in selected:
        try:
            mode = "http" if args.paperpass_live else "mock"
            provider = build_paperpass_provider(mode=mode)
            comp = provider.run_check(parsed.text, filename, parsed.word_count)
            comp.setdefault("provider", f"paperpass_{getattr(provider, 'provider_mode', 'http')}")
            comp.setdefault("providerMode", getattr(provider, "provider_mode", "http"))
            comp.setdefault(
                "providerModeLabel",
                "真实 PaperPass 上游" if getattr(provider, "provider_mode", "http") == "http" else "演示模式（非真实 PaperPass）",
            )
            if comp.get("status") not in ("completed", "ok"):
                comp["status"] = "failed"
            components["paperpass"] = comp
        except Exception as exc:
            components["paperpass"] = {"status": "failed", "error": str(exc) or "PaperPass 上游失败"}

    if "academic" in selected:
        client = None
        try:
            client = AcademicSourcesClient(timeout=float(args.academic_timeout or 6.0), mailto=os.getenv("PAPERFORGE_ACADEMIC_MAILTO") or None)
            comp = client.combined_check(parsed.text, title_hint=parsed.title_hint)
            comp.setdefault("provider", "academic_sources")
            comp.setdefault("providerLabel", "OpenAlex / Crossref / Semantic Scholar（仅题录摘要）")
            comp.setdefault("sources", [])
            comp.setdefault("fragments", [])
            if comp.get("status") not in ("ok", "partial", "empty"):
                comp["status"] = "failed"
            components["academic"] = comp
        except Exception as exc:
            components["academic"] = {"status": "failed", "error": str(exc) or "公开学术源暂时不可用"}
        finally:
            if client is not None:
                client.close()

    if "private" in selected:
        try:
            engine = SimilarityEngine()
            comp = engine.against_library(parsed.text, library_sources)
            comp["status"] = "ok"
            comp["provider"] = "private_library"
            comp["providerLabel"] = "自建库纵向查重"
            comp["libraryName"] = args.library_name or "自建库（本地文件）"
            components["private"] = comp
        except Exception as exc:
            components["private"] = {"status": "failed", "error": str(exc) or "自建库互查失败"}

    if "aigc" in selected:
        try:
            external = None if args.no_external_aigc else build_external_from_env()
            comp = run_aigc(parsed.text, external)
            comp["status"] = "ok"
            components["aigc"] = comp
        except Exception as exc:
            components["aigc"] = {"status": "failed", "error": str(exc) or "AIGC 预检失败"}

    task = {
        "id": args.task_id or f"cli-{datetime.now().strftime('%Y%m%d%H%M%S')}",
        "kind": "check",
        "file_name_masked": mask_filename(filename),
        "word_count": parsed.word_count,
        "check_types": selected,
    }
    full: dict[str, Any] = {
        "version": 1,
        "taskId": task["id"],
        "kind": "check",
        "generatedAt": _iso_now(),
        "file": task["file_name_masked"],
        "wordCount": parsed.word_count,
        "charCount": parsed.char_count,
        "citations": {
            "wordCount": parsed.word_count,
            "citationCount": int(round(parsed.word_count * parsed.citation_rate)) if getattr(parsed, "citation_rate", None) is not None else None,
        },
        "checkTypes": selected,
        "paperpass": components["paperpass"],
        "academic": components["academic"],
        "private": components["private"],
        "aigc": components["aigc"],
    }
    # parsed 没有 citation_rate 字段时移除占位
    if getattr(parsed, "citation_rate", None) is None:
        full.pop("citations", None)
    full["summary"] = build_check_summary(full)
    if warnings_extra:
        full["warnings"] = warnings_extra

    _emit_reports(task, full, args, default_stem=Path(args.file).stem if args.file else "文本检测")
    if args.json_stdout and not args.json:
        print(json.dumps(full, ensure_ascii=False, indent=2))
    else:
        _print_check_summary(full)
    if args.fail_on_risk:
        _print_risk(full)
    return 0


def _print_check_summary(full: dict) -> None:
    s = full.get("summary") or build_check_summary(full)
    print(f"{__product_name__} 检测结果（任务 {full.get('taskId', '-')}）")
    print(f"- 综合风险：{s.get('overallLabel', '-')}；最高文本相似度：{s.get('maxSimilarity', '-')}%")
    if s.get("paperpassSimilarity") is not None:
        pp = full.get("paperpass") or {}
        print(f"- PaperPass 公共库：{s['paperpassSimilarity']}%（{pp.get('providerModeLabel', '-')}）")
    if s.get("academicSimilarity") is not None:
        print(f"- 公开学术源：{s['academicSimilarity']}%（仅题录与摘要）")
    if s.get("privateSimilarity") is not None:
        print(f"- 自建库互查：{s['privateSimilarity']}%")
    if s.get("aigcScore") is not None:
        print(f"- AIGC 疑似度：{s['aigcScore']}（{s.get('aigcBandLabel', '-')}）")
    for key in CHECK_ORDER:
        comp = full.get(key) or {}
        if comp.get("status") == "failed":
            print(f"- {CHECK_LABELS[key]}：未完成（{comp.get('error') or '服务异常'}）")
    print("- 声明：本报告为提交前自查参考，不等同于学校或官方检测机构的最终结论。")


def _print_risk(full: dict) -> None:
    s = full.get("summary") or {}
    print(f"RISK_LEVEL={s.get('overallLevel', 'unknown')}")


def _emit_reports(task: dict, full: dict, args: argparse.Namespace, *, default_stem: str) -> None:
    html_out = getattr(args, "html", None)
    md_out = getattr(args, "md", None)
    pdf_out = getattr(args, "pdf", None)
    docx_out = getattr(args, "docx", None)
    json_out = getattr(args, "json", None)
    out_dir = getattr(args, "out_dir", None)
    if out_dir:
        base = Path(out_dir)
        if not html_out:
            html_out = str(base / f"{default_stem}_报告.html")
        if not md_out:
            md_out = str(base / f"{default_stem}_报告.md")
        if not pdf_out:
            pdf_out = str(base / f"{default_stem}_报告.pdf")
        if not docx_out:
            docx_out = str(base / f"{default_stem}_报告.docx")
        if not json_out:
            json_out = str(base / f"{default_stem}_结果.json")
    if html_out:
        _write_bytes(html_out, render_check_html(task, full).encode("utf-8"))
        _eprint(f"[已生成] HTML：{html_out}")
    if md_out:
        _write_bytes(md_out, render_check_md(task, full).encode("utf-8"))
        _eprint(f"[已生成] Markdown：{md_out}")
    if pdf_out:
        _write_bytes(pdf_out, render_check_pdf(task, full))
        _eprint(f"[已生成] PDF：{pdf_out}")
    if docx_out:
        _write_bytes(docx_out, render_check_docx(task, full))
        _eprint(f"[已生成] Word：{docx_out}")
    if json_out:
        _write_json_file(json_out, full)
        _eprint(f"[已生成] JSON：{json_out}")


# ---------------------------------------------------------------------------
# library check
# ---------------------------------------------------------------------------
def _run_library_check(args: argparse.Namespace) -> int:
    if not args.file:
        _eprint("请至少通过 --file 指定 1 篇待检测/互查文档")
        return 2
    parsed_docs = []
    for f in args.file:
        try:
            parsed = _parse_document_file(f)
        except Exception as exc:
            _eprint(f"解析失败：{f}（{exc}）")
            return 2
        title = (parsed.title_hint or "").strip() or _stem(Path(f).stem, Path(f).name)
        parsed_docs.append((title, parsed))

    engine = SimilarityEngine()
    task_id = args.task_id or f"cli-lib-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    mode = args.mode
    if mode == "horizontal":
        if len(parsed_docs) < 2:
            _eprint("横向互查至少需要 2 篇文档（--file 多次传入）")
            return 2
        docs = [
            {"id": f"doc-{i + 1}", "title": title, "text": parsed.text, "wordCount": parsed.word_count}
            for i, (title, parsed) in enumerate(parsed_docs)
        ]
        res = engine.horizontal_check(docs)
        full: dict[str, Any] = {
            "version": 1,
            "taskId": task_id,
            "kind": "library_batch",
            "mode": "horizontal",
            "generatedAt": _iso_now(),
            "documentCount": len(docs),
            "result": res,
        }
    else:
        lib_sources, warnings = _load_library_sources(args.library_file or [], args.library_dir or [])
        for w in warnings:
            _eprint(f"[警告] {w}")
        if not lib_sources:
            _eprint("[提示] 自建库为空：纵向查重将返回 0% 并附说明（可通过 --library-dir / --library-file 提供比对库）")
        documents_out = []
        for i, (title, parsed) in enumerate(parsed_docs):
            comp = engine.against_library(parsed.text, lib_sources)
            comp["status"] = "ok"
            comp["provider"] = "private_library"
            comp["libraryName"] = args.library_name or "自建库（本地文件）"
            documents_out.append({"docId": f"doc-{i + 1}", "title": title, "wordCount": parsed.word_count, "library": comp})
        full = {
            "version": 1,
            "taskId": task_id,
            "kind": "library_batch",
            "mode": "vertical",
            "generatedAt": _iso_now(),
            "libraryName": args.library_name or "自建库（本地文件）",
            "libraryDocCount": len(lib_sources),
            "documents": documents_out,
        }
    full["summary"] = build_batch_summary(full)
    task = {
        "id": task_id,
        "kind": "library_batch",
        "mode": mode,
        "document_count": len(parsed_docs),
    }
    default_stem = "自建库互查" if mode == "horizontal" else "自建库纵向查重"
    _emit_reports(task, full, args, default_stem=default_stem)
    if getattr(args, "json_stdout", False) and not getattr(args, "json", None):
        print(json.dumps(full, ensure_ascii=False, indent=2))
    else:
        s = full["summary"]
        print(f"{__product_name__} 自建库{'横向互查' if mode == 'horizontal' else '纵向查重'}结果（任务 {task_id}）")
        print(f"- 文档数量：{len(parsed_docs)}；最高相似度：{s.get('maxSimilarity', 0)}%")
        if mode == "vertical":
            print(f"- 比对库文档数：{len(lib_sources)}")
            for d in full.get("documents", []):
                lib = d.get("library") or {}
                print(f"  · {d.get('title', '')}：{lib.get('similarity', 0)}%（命中片段 {len(lib.get('fragments') or [])} 条）")
        else:
            for pair in (full.get("result", {}).get("pairs") or [])[:10]:
                print(f"  · {pair.get('docATitle', '')} ↔ {pair.get('docBTitle', '')}：{pair.get('similarity', 0)}%")
    return 0


# ---------------------------------------------------------------------------
# rewrite
# ---------------------------------------------------------------------------
def _run_rewrite(args: argparse.Namespace) -> int:
    mode = args.mode
    if args.file and args.file.lower().endswith(".docx"):
        p = Path(args.file)
        if not p.is_file():
            _eprint(f"文件不存在：{p}")
            return 2
        data = p.read_bytes()
        out_bytes, report = rewrite_docx(data, mode)
        out_path = Path(args.output) if args.output else p.with_name(f"{p.stem}_改写.docx")
        if args.dry_run:
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(out_bytes)
        if args.report_json:
            _write_json_file(args.report_json, report)
        print(f"Word 改写完成：{out_path}")
        print(f"- 改写段落：{report.get('paragraphsChanged', report.get('changedParagraphs', '-'))}；改动处：{report.get('changesCount', '-')}")
        print("- 已保留标题/题注/目录/参考文献/表格/图片/公式，请逐句核对后使用。")
        return 0

    if args.file:
        p = Path(args.file)
        if not p.is_file():
            _eprint(f"文件不存在：{p}")
            return 2
        raw = p.read_bytes()
        text = raw.decode("utf-8-sig", errors="replace")
    else:
        text = args.text or ""
    result = rewrite_text(text, mode)
    if args.report_json:
        _write_json_file(args.report_json, result)
    if args.dry_run:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    out_text = result.get("rewrittenText", "")
    if args.output:
        _write_bytes(args.output, out_text.encode("utf-8"))
        print(f"改写完成：{args.output}")
        print(f"- 引擎：{result.get('engineLabel', '-')}；改动处：{result.get('changesCount', 0)}；字符 {result.get('stats', {}).get('charsBefore', '-')} → {result.get('stats', {}).get('charsAfter', '-')}")
    else:
        print(out_text)
    return 0


# ---------------------------------------------------------------------------
# format & profile
# ---------------------------------------------------------------------------
def _parse_meta(items: list[str] | None) -> dict[str, str]:
    meta: dict[str, str] = {}
    for raw in items or []:
        if "=" not in raw:
            raise ValueError(f"--meta 需为 key=value 格式：{raw}")
        k, v = raw.split("=", 1)
        k = k.strip()
        if k:
            meta[k] = v.strip()
    return meta


def _run_format(args: argparse.Namespace) -> int:
    p = Path(args.file)
    if not p.is_file():
        _eprint(f"文件不存在：{p}")
        return 2
    try:
        profile_source: str | dict = args.profile
        if args.profile_file:
            profile_source = _read_json_file(args.profile_file)
        data = p.read_bytes()
        metadata = _parse_meta(args.meta)
        options: dict[str, Any] = {}
        if args.no_three_line:
            options["three_line_tables"] = False
        if args.generate_cover:
            options["generate_cover"] = True
        if args.no_header:
            options["header_include_on_front"] = False
        out_bytes, report = format_docx(data, profile_source, metadata=metadata, options=options)
    except (FormatError, ValueError, DocumentParseError) as exc:
        _eprint(f"排版失败：{exc}")
        return 1
    report["dryRun"] = bool(args.dry_run)
    if args.report_json:
        _write_json_file(args.report_json, report)
    if args.dry_run:
        if args.json_stdout:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(f"排版预检报告（规则：{report.get('profile', {}).get('name', '-')}）")
            for c in report.get("checks") or []:
                print(f"- [{'通过' if c.get('passed') else '需检查'}] {c.get('label')}：{c.get('detail')}")
            for w in report.get("warnings") or []:
                print(f"- 提醒：{w}")
            print("- 未写入输出文件（--dry-run）")
        return 0
    out_path = Path(args.output) if args.output else p.with_name(f"{p.stem}_排版.docx")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(out_bytes)
    if args.json_stdout:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"排版完成：{out_path}")
        print(f"- 规则：{report.get('profile', {}).get('name', '-')}；校验项全部通过：{'是' if report.get('allPassed') else '否'}")
        for w in report.get("warnings") or []:
            print(f"- 提醒：{w}")
        print("- 提示：目录页码需在 Word/WPS 中允许更新域后自动刷新；原文文字内容已逐段指纹校验未被改动。")
    return 0


def _run_profile(args: argparse.Namespace) -> int:
    action = args.profile_action
    if action == "list":
        rows = []
        for p in list_builtin_profiles():
            rows.append({"id": p.get("id"), "name": p.get("name"), "school": p.get("school"), "description": p.get("description")})
        if args.json_stdout:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            for r in rows:
                print(f"- {r['id']}：{r['name']}（{r.get('school') or '通用'}）")
        return 0
    if action == "show":
        try:
            prof = get_builtin_profile(args.id) if args.id in ("dxat", "generic") else load_profile(args.id)
        except Exception as exc:
            _eprint(f"读取规则失败：{exc}")
            return 1
        print(json.dumps(prof, ensure_ascii=False, indent=2))
        return 0
    if action == "validate":
        try:
            raw = _read_json_file(args.source) if Path(args.source).is_file() else json.loads(args.source)
            prof = normalize_profile(raw)
        except Exception as exc:
            _eprint(f"规则校验失败：{exc}")
            return 1
        print(f"规则有效：{prof.get('name', '-')}（id={prof.get('id', '-')}，样式 {len(prof.get('styles') or {})} 组）")
        return 0
    if action == "parse-requirements":
        p = Path(args.file)
        if not p.is_file():
            _eprint(f"文件不存在：{p}")
            return 2
        try:
            result = parse_requirements_docx(p.read_bytes())
        except Exception as exc:
            _eprint(f"解析失败：{exc}")
            return 1
        profile = result.get("profile") or result
        out = args.output
        if out:
            _write_json_file(out, profile)
            print(f"已解析并写入规则：{out}")
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        ev = result.get("evidence") or []
        ws = result.get("warnings") or []
        if out:
            print(f"- 识别证据：{len(ev)} 条；提醒：{len(ws)} 条（请人工复核后使用）")
            for w in ws[:8]:
                print(f"  · {w}")
        return 0
    _eprint("未知 profile 子命令")
    return 2


# ---------------------------------------------------------------------------
# report / serve / doctor
# ---------------------------------------------------------------------------
def _run_render_report(args: argparse.Namespace) -> int:
    try:
        full = _read_json_file(args.result)
        task = _read_json_file(args.task) if args.task else {
            "id": full.get("taskId") or "report",
            "kind": full.get("kind") or "check",
            "file_name_masked": full.get("file") or "",
            "word_count": full.get("wordCount") or 0,
            "document_count": full.get("documentCount") or 0,
            "check_types": full.get("checkTypes") or [],
            "mode": full.get("mode"),
        }
    except Exception as exc:
        _eprint(f"读取结果 JSON 失败：{exc}")
        return 2
    stem = Path(args.result).stem
    if args.html:
        _write_bytes(args.html, render_check_html(task, full).encode("utf-8"))
        print(f"已生成 HTML：{args.html}")
    if args.md:
        _write_bytes(args.md, render_check_md(task, full).encode("utf-8"))
        print(f"已生成 Markdown：{args.md}")
    if args.pdf:
        _write_bytes(args.pdf, render_check_pdf(task, full))
        print(f"已生成 PDF：{args.pdf}")
    if getattr(args, "docx", None):
        _write_bytes(args.docx, render_check_docx(task, full))
        print(f"已生成 Word：{args.docx}")
    if not (args.html or args.md or args.pdf or getattr(args, "docx", None)):
        _write_bytes(f"{stem}.html", render_check_html(task, full).encode("utf-8"))
        print(f"已生成 HTML：{stem}.html")
    return 0


def _run_serve(args: argparse.Namespace) -> int:
    if args.data_dir:
        os.environ["PAPERFORGE_DATA_DIR"] = str(Path(args.data_dir).resolve())
    try:
        import uvicorn
    except Exception as exc:
        _eprint(f"缺少 uvicorn，请先执行 pip install -e .：{exc}")
        return 1
    _eprint(f"启动 {__product_name__} v{__version__}：http://{args.host}:{args.port}（数据目录 {os.getenv('PAPERFORGE_DATA_DIR') or (Path.cwd() / 'var')}）")
    uvicorn.run(
        "paperforge.platform.app:app",
        host=args.host,
        port=int(args.port),
        reload=bool(args.reload),
        log_level=args.log_level,
    )
    return 0


def _run_doctor(args: argparse.Namespace) -> int:
    import platform

    print(f"{__product_name__} v{__version__}")
    print(f"- Python：{platform.python_version()}（{platform.system()} {platform.release()}）")
    checks = []
    for mod in ("fastapi", "uvicorn", "docx", "pypdf", "lxml", "httpx", "sqlalchemy", "reportlab", "cryptography"):
        try:
            __import__(mod)
            checks.append((mod, True))
        except Exception:
            checks.append((mod, False))
    missing = [m for m, ok in checks if not ok]
    print(f"- 依赖：{'完整' if not missing else '缺少 ' + ', '.join(missing)}")
    data_dir = Path(os.getenv("PAPERFORGE_DATA_DIR") or (Path.cwd() / "var"))
    print(f"- 默认数据目录：{data_dir}（存在：{'是' if data_dir.exists() else '否'}）")
    print(f"- PaperPass 模式：{os.getenv('PAPERFORGE_PAPERPASS_MODE', 'mock')}（mock 为演示模式，非真实 PaperPass）")
    print(f"- 支付网关：{os.getenv('PAPERFORGE_PAYMENT_GATEWAY', 'mock')}")
    warn = []
    if os.getenv("PAPERFORGE_SECRET_KEY", "") in ("", "paperforge-dev-secret-change-me-please-32bytes"):
        warn.append("PAPERFORGE_SECRET_KEY 仍为默认值，生产环境必须修改")
    if os.getenv("PAPERFORGE_ADMIN_PASSWORD", "") in ("", "Admin@123456"):
        warn.append("管理员密码仍为默认值 Admin@123456，生产环境请通过 PAPERFORGE_ADMIN_PASSWORD 修改")
    if os.getenv("PAPERFORGE_PAYMENT_GATEWAY", "mock") == "mock":
        warn.append("支付网关为 Mock 演示模式，不会产生真实扣款")
    for w in warn:
        print(f"- 提醒：{w}")
    if missing:
        return 1
    return 0


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------
def _add_report_outputs(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--html", help="输出 HTML 报告路径")
    parser.add_argument("--md", help="输出 Markdown 报告路径")
    parser.add_argument("--pdf", help="输出 PDF 报告路径")
    parser.add_argument("--docx", help="输出 Word (.docx) 报告路径")
    parser.add_argument("--json", help="输出完整结果 JSON 路径")
    parser.add_argument("--out-dir", help="批量输出目录：自动生成 HTML/MD/PDF/DOCX/JSON")


def _run_preflight(args) -> int:
    p = Path(args.file)
    if not p.is_file():
        raise DocumentParseError(f"文件不存在：{p}")
    report = preflight_document(p.read_bytes(), p.name)
    if args.json:
        _write_json_file(args.json, report)
    if args.md:
        _write_bytes(args.md, report["markdown"].encode("utf-8"))
    if args.docx:
        _write_bytes(args.docx, render_preflight_docx(report))
    if args.json_stdout:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    f = report["file"]
    print(f"论文体检：{f['name']}（{f['format']}，约 {f['wordCount']} 字）")
    print(f"综合得分：{report['score']}/100（{report['grade']}）")
    for d in report["dimensions"]:
        print(f"  - {d['label']}：{d['score']:g}/{d['max']}（{d['summary']}）")
    print("优先修改清单：")
    for a in report["actions"]:
        print(f"  {a['priority']}. [{a['severity']}] {a['title']}：{a['detail']}")
    if not args.no_disclaimer:
        print(f"\n{report['disclaimer']}")
    return 0


def _run_refs(args) -> int:
    if args.text:
        text = args.text
    elif args.file:
        p = Path(args.file)
        if not p.is_file():
            raise DocumentParseError(f"文件不存在：{p}")
        if p.suffix.lower() in {".docx", ".pdf"}:
            text = extract_references_from_document(p.read_bytes(), p.name)
        else:
            text = p.read_text(encoding="utf-8-sig")
    else:
        raise DocumentParseError("请提供参考文献文件，或使用 --text 直接输入文本")
    report = analyze_references(text)
    if args.json:
        _write_json_file(args.json, report)
    if args.md:
        _write_bytes(args.md, report.get("markdown", "").encode("utf-8"))
    if args.docx:
        _write_bytes(args.docx, render_references_docx(report))
    if args.json_stdout:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    s = report["stats"]
    print(f"参考文献整理：共识别 {s['total']} 条，已规范化 {s['normalizedCount']} 条，疑似重复 {s['duplicateCount']} 条")
    print(f"自动补全类型标识 {s['typeInferredCount']} 条 · 缺少年份 {s['missingYearCount']} 条 · 缺少出处 {s['missingSourceCount']} 条")
    for it in report.get("issues", []):
        print(f"  - [{it['severity']}] {it['message']}")
    print("\n规范化结果：")
    print(report.get("formattedText") or "（无有效条目）")
    if not args.no_disclaimer:
        print(f"\n{report['disclaimer']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="paperforge", description=f"{__product_name__} 命令行工具（排版 / 查重 / AIGC 预检 / 辅助改写）")
    parser.add_argument("--version", action="version", version=f"{__product_name__} {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="启动 Web 工作台与 HTTP API 服务")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.add_argument("--data-dir", help="数据目录（默认 cwd/var，或环境变量 PAPERFORGE_DATA_DIR）")
    p_serve.add_argument("--reload", action="store_true")
    p_serve.add_argument("--log-level", default="info")
    p_serve.set_defaults(func=_run_serve)

    p_doc = sub.add_parser("doctor", help="检查运行环境、依赖与安全配置")
    p_doc.set_defaults(func=_run_doctor)

    p_check = sub.add_parser("check", help="论文多引擎检测（PaperPass / 公开学术源 / 自建库 / AIGC）")
    p_check.add_argument("file", nargs="?", help="待检测文档（.docx / .pdf / .txt / .md）")
    p_check.add_argument("--text", help="直接输入文本（与 file 二选一）")
    p_check.add_argument("--types", default="paperpass,aigc", help="逗号分隔检测项：paperpass,academic,private,aigc（默认 paperpass,aigc）")
    p_check.add_argument("--library-dir", action="append", default=[], help="自建库目录（递归载入 .docx/.pdf/.txt/.md）")
    p_check.add_argument("--library-file", action="append", default=[], help="自建库文件（可多次）")
    p_check.add_argument("--library-name", default="", help="自建库显示名称")
    p_check.add_argument("--paperpass-live", action="store_true", help="使用真实 PaperPass 上游（需配置 PAPERFORGE_PAPERPASS_API_URL/TOKEN）")
    p_check.add_argument("--academic-timeout", type=float, default=6.0)
    p_check.add_argument("--no-external-aigc", action="store_true", help="禁用外部 AIGC 服务，仅使用本地启发式")
    p_check.add_argument("--task-id", default="")
    p_check.add_argument("--json-stdout", action="store_true", help="将完整结果 JSON 打印到标准输出")
    p_check.add_argument("--fail-on-risk", action="store_true", help="额外输出 RISK_LEVEL=low/medium/high，便于脚本判断")
    _add_report_outputs(p_check)
    p_check.set_defaults(func=_run_check)

    p_pre = sub.add_parser("preflight", help="免费论文体检（结构 / 引用 / 行文 / 规范，本地离线）")
    p_pre.add_argument("file", help="待体检文档（.docx / .pdf / .txt / .md）")
    p_pre.add_argument("--json", help="输出完整体检 JSON 路径")
    p_pre.add_argument("--md", help="输出 Markdown 体检报告路径")
    p_pre.add_argument("--docx", help="输出可编辑 Word (.docx) 体检报告路径")
    p_pre.add_argument("--json-stdout", action="store_true", help="将完整体检 JSON 打印到标准输出")
    p_pre.add_argument("--no-disclaimer", action="store_true", help="终端摘要不打印免责声明")
    p_pre.set_defaults(func=_run_preflight)

    p_refs = sub.add_parser("refs", help="参考文献工坊：规范化 GB/T 7714 常见格式、检查重复与缺项")
    p_refs.add_argument("file", nargs="?", help="参考文献文件（.txt/.md 文献列表，或含“参考文献”章节的 .docx/.pdf）")
    p_refs.add_argument("--text", help="直接输入参考文献文本（与 file 二选一）")
    p_refs.add_argument("--docx", help="输出可编辑 Word (.docx) 文献清单路径")
    p_refs.add_argument("--md", help="输出 Markdown 清单路径")
    p_refs.add_argument("--json", help="输出完整结果 JSON 路径")
    p_refs.add_argument("--json-stdout", action="store_true", help="将完整结果 JSON 打印到标准输出")
    p_refs.add_argument("--no-disclaimer", action="store_true", help="终端摘要不打印免责声明")
    p_refs.set_defaults(func=_run_refs)

    p_lib = sub.add_parser("library", help="自建库互查（本地文件离线模式）")
    lib_sub = p_lib.add_subparsers(dest="profile_action", required=True)
    p_lc = lib_sub.add_parser("check", help="纵向查重（对照库文件）或横向互查（多篇两两比对）")
    p_lc.add_argument("--mode", choices=("vertical", "horizontal"), default="vertical")
    p_lc.add_argument("--file", action="append", required=True, help="待查文档，可多次传入（横向至少 2 篇）")
    p_lc.add_argument("--library-dir", action="append", default=[], help="纵向查重的自建库目录")
    p_lc.add_argument("--library-file", action="append", default=[], help="纵向查重的自建库文件，可多次传入")
    p_lc.add_argument("--library-name", default="")
    p_lc.add_argument("--task-id", default="")
    p_lc.add_argument("--json-stdout", action="store_true")
    _add_report_outputs(p_lc)
    p_lc.set_defaults(func=_run_library_check)

    p_rw = sub.add_parser("rewrite", help="辅助改写（文本 / Word，保留数字引用与专有名词）")
    p_rw.add_argument("file", nargs="?", help="输入文件：.docx 走 Word 段落改写，其他按 UTF-8 文本处理")
    p_rw.add_argument("--text", help="直接输入文本（与 file 二选一）")
    p_rw.add_argument("--mode", choices=("light", "balanced", "deep"), default="balanced")
    p_rw.add_argument("-o", "--output", help="输出路径（默认：Word 为 <原名>_改写.docx；文本不指定时打印到标准输出）")
    p_rw.add_argument("--report-json", help="改写统计报告 JSON 输出路径")
    p_rw.add_argument("--dry-run", action="store_true", help="不写输出文件，仅打印统计 JSON")
    p_rw.set_defaults(func=_run_rewrite)

    p_fmt = sub.add_parser("format", help="按学校规则对 Word 论文排版")
    p_fmt.add_argument("file", help="待排版论文 .docx")
    p_fmt.add_argument("--profile", default="generic", help="内置规则 id（dxat / generic）")
    p_fmt.add_argument("--profile-file", help="自定义规则 JSON 文件（优先于 --profile）")
    p_fmt.add_argument("-o", "--output", help="输出路径（默认 <原名>_排版.docx）")
    p_fmt.add_argument("--dry-run", action="store_true", help="仅生成排版预检报告，不写 Word 文件")
    p_fmt.add_argument("--meta", action="append", default=[], help="封面/页眉元数据 key=value，可多次，如 --meta 姓名=张三")
    p_fmt.add_argument("--no-three-line", action="store_true", help="不自动处理三线表")
    p_fmt.add_argument("--generate-cover", action="store_true", help="缺少封面时按规则生成")
    p_fmt.add_argument("--no-header", action="store_true", help="前置部分不显示页眉")
    p_fmt.add_argument("--report-json", help="排版校验报告 JSON 输出路径")
    p_fmt.add_argument("--json-stdout", action="store_true")
    p_fmt.set_defaults(func=_run_format)

    p_prof = sub.add_parser("profile", help="学校排版规则管理")
    prof_sub = p_prof.add_subparsers(dest="profile_action", required=True)
    pp_list = prof_sub.add_parser("list", help="列出内置规则")
    pp_list.add_argument("--json-stdout", action="store_true")
    pp_list.set_defaults(func=_run_profile)
    pp_show = prof_sub.add_parser("show", help="查看内置规则详情")
    pp_show.add_argument("id", help="规则 id（dxat / generic）")
    pp_show.set_defaults(func=_run_profile)
    pp_val = prof_sub.add_parser("validate", help="校验自定义规则 JSON 是否有效")
    pp_val.add_argument("source", help="规则 JSON 文件路径或 JSON 字符串")
    pp_val.set_defaults(func=_run_profile)
    pp_parse = prof_sub.add_parser("parse-requirements", help="从学校格式要求 Word 解析规则 JSON")
    pp_parse.add_argument("file", help="学校格式要求 .docx")
    pp_parse.add_argument("-o", "--output", help="输出规则 JSON 路径（不指定则打印完整解析结果）")
    pp_parse.set_defaults(func=_run_profile)

    p_rep = sub.add_parser("report", help="将已保存的检测结果 JSON 渲染为 HTML/Markdown/PDF/Word")
    p_rep.add_argument("--result", required=True, help="完整结果 JSON（check --json 输出）")
    p_rep.add_argument("--task", help="任务元信息 JSON（可选）")
    p_rep.add_argument("--html")
    p_rep.add_argument("--md")
    p_rep.add_argument("--pdf")
    p_rep.add_argument("--docx")
    p_rep.set_defaults(func=_run_render_report)
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except DocumentParseError as exc:
        _eprint(f"文档解析失败：{exc}")
        return 1
    except (RewriteError, PaperPassError) as exc:
        _eprint(f"处理失败：{exc}")
        return 1
    except KeyboardInterrupt:
        _eprint("已取消")
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())