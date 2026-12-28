"""检测报告生成：摘要、HTML / Markdown / PDF 导出（全部离线，自包含样式）。

隐私说明：报告中仅包含命中片段摘录与指标摘要，不包含用户论文全文。
"""
from __future__ import annotations

from html import escape
from io import BytesIO
from typing import Any

BRAND = "PaperForge 论文工坊"

COMPONENT_LABELS = {
    "paperpass": "PaperPass 公共库检测",
    "academic": "公开学术源预检",
    "private": "自建库纵横互查",
    "aigc": "AIGC 疑似度预检",
}

STANDARD_DISCLAIMERS = [
    "本报告为提交前自查参考，不等同于学校或任何官方检测机构的最终结论。",
    "PaperPass 公共库结果由上游检测服务返回，具体口径以 PaperPass 官方报告为准；平台不接入知网。",
    "公开学术源（OpenAlex / Crossref / Semantic Scholar）仅比对题录与摘要，覆盖范围有限，不替代全库查重。",
    "自建库互查仅在授权成员范围内比对，默认不入库，仅主动勾选或管理员导入的文档参与。",
    "AIGC 疑似度由可解释文本特征或外部参考服务估算，不承诺降低 AI 率或保证通过检测。",
]

OVERALL_LABELS = {
    "low": "总体风险较低",
    "medium": "总体风险中等",
    "high": "总体风险偏高",
    "unknown": "暂无可评估指标",
}


def _is_ok(comp: dict | None) -> bool:
    return isinstance(comp, dict) and comp.get("status") in ("ok", "completed", "partial", "empty")


def _comp_failed(comp: dict | None) -> bool:
    return isinstance(comp, dict) and comp.get("status") in ("failed", "error")


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value))
    except (TypeError, ValueError):
        return None


def build_check_summary(full: dict) -> dict:
    """从完整结果生成轻量摘要（不含片段原文）。"""
    full = full or {}
    pp = full.get("paperpass") or {}
    acad = full.get("academic") or {}
    priv = full.get("private") or {}
    aigc = full.get("aigc") or {}

    pp_sim = round(_num(pp.get("similarity")) or 0.0, 1) if _is_ok(pp) and pp.get("status") != "not_selected" else None
    acad_sim = round(_num(acad.get("similarity")) or 0.0, 1) if _is_ok(acad) else None
    priv_sim = round(_num(priv.get("similarity")) or 0.0, 1) if _is_ok(priv) else None
    aigc_score = round(_num(aigc.get("score")) or 0.0, 1) if _is_ok(aigc) else None
    sim_values = [v for v in (pp_sim, acad_sim, priv_sim) if v is not None]
    max_sim = max(sim_values) if sim_values else None

    failed = []
    selected = []
    for key in ("paperpass", "academic", "private", "aigc"):
        comp = full.get(key) or {}
        status = comp.get("status")
        if status and status != "not_selected":
            selected.append(key)
        if _comp_failed(comp) or status == "failed":
            failed.append(key)

    if max_sim is not None and max_sim >= 40 or (aigc_score is not None and aigc_score >= 65):
        overall = "high"
    elif (max_sim is not None and max_sim >= 15) or (aigc_score is not None and aigc_score >= 35):
        overall = "medium"
    elif max_sim is None and aigc_score is None:
        overall = "unknown"
    else:
        overall = "low"

    sources_count = 0
    fragments_count = 0
    for comp in (pp, acad, priv):
        if isinstance(comp, dict):
            if isinstance(comp.get("sources"), list):
                sources_count += len(comp["sources"])
            if isinstance(comp.get("fragments"), list):
                fragments_count += len(comp["fragments"])

    return {
        "paperpassSimilarity": pp_sim,
        "academicSimilarity": acad_sim,
        "privateSimilarity": priv_sim,
        "maxSimilarity": max_sim,
        "aigcScore": aigc_score,
        "aigcBand": (aigc.get("band") if _is_ok(aigc) else None),
        "aigcBandLabel": (aigc.get("bandLabel") if _is_ok(aigc) else None),
        "overallLevel": overall,
        "overallLabel": OVERALL_LABELS[overall],
        "selectedComponents": selected,
        "failedComponents": failed,
        "sourcesCount": sources_count,
        "fragmentsCount": fragments_count,
        "refundCents": int((full.get("refund") or {}).get("amountCents") or 0),
    }


def build_batch_summary(full: dict) -> dict:
    full = full or {}
    mode = full.get("mode") or ""
    if mode == "horizontal":
        res = full.get("result") or {}
        pairs = res.get("pairs") or []
        docs = res.get("byDoc") or []
        max_sim = _num(res.get("similarity")) or 0.0
        return {
            "mode": "horizontal",
            "documentCount": int(res.get("documentCount") or len(docs)),
            "pairCount": int(res.get("pairCount") or len(pairs)),
            "maxSimilarity": round(max_sim, 1),
            "maxPair": (f"{pairs[0].get('docATitle')} ↔ {pairs[0].get('docBTitle')}" if pairs else ""),
            "overallLevel": "high" if max_sim >= 40 else "medium" if max_sim >= 15 else "low",
            "overallLabel": "偏高风险" if max_sim >= 40 else "中等风险" if max_sim >= 15 else "较低风险",
            "refundCents": int((full.get("refund") or {}).get("amountCents") or 0),
        }
    docs = full.get("documents") or []
    max_sim = 0.0
    matched = 0
    for d in docs:
        sim = _num((d.get("library") or {}).get("similarity")) or 0.0
        max_sim = max(max_sim, sim)
        if sim > 0:
            matched += 1
    return {
        "mode": "vertical",
        "documentCount": len(docs),
        "matchedDocuments": matched,
        "maxSimilarity": round(max_sim, 1),
        "overallLevel": "high" if max_sim >= 40 else "medium" if max_sim >= 15 else "low",
        "overallLabel": "偏高风险" if max_sim >= 40 else "中等风险" if max_sim >= 15 else "较低风险",
        "refundCents": int((full.get("refund") or {}).get("amountCents") or 0),
    }


def summarize_result(kind: str, full: dict) -> dict:
    if kind == "library_batch":
        return build_batch_summary(full)
    return build_check_summary(full)


# ---------------------------------------------------------------------------
# HTML helpers
# ---------------------------------------------------------------------------


def _highlight(excerpt: str, start: Any, end: Any) -> str:
    text = str(excerpt or "")
    try:
        s = max(0, min(len(text), int(start)))
    except (TypeError, ValueError):
        s = 0
    try:
        e = max(s, min(len(text), int(end)))
    except (TypeError, ValueError):
        e = len(text)
    if e <= s:
        return escape(text)
    return f"{escape(text[:s])}<mark>{escape(text[s:e])}</mark>{escape(text[e:])}"


def _badge_class(level: str) -> str:
    return {"low": "ok", "medium": "warn", "high": "bad"}.get(level or "", "muted")


def _safe_href(url: Any) -> str | None:
    if isinstance(url, str) and url.startswith(("http://", "https://")) and len(url) <= 500:
        return escape(url, quote=True)
    return None


def _score_card(label: str, value: str, sub: str, tone: str = "") -> str:
    return (
        f'<div class="card {tone}"><div class="card-label">{escape(label)}</div>'
        f'<div class="card-value">{escape(value)}</div><div class="card-sub">{escape(sub)}</div></div>'
    )


def _render_sources(sources: list[dict]) -> str:
    if not sources:
        return ""
    rows = []
    for src in sources[:60]:
        title = escape(str(src.get("title") or "未命名来源"))
        href = _safe_href(src.get("url"))
        if href:
            title = f'<a href="{href}" rel="noopener noreferrer" target="_blank">{title}</a>'
        rows.append(
            "<tr>"
            f"<td>{title}</td>"
            f"<td>{escape(str(src.get('sourceType') or '-'))}</td>"
            f"<td>{escape(str(src.get('similarity', '-')))}</td>"
            f"<td>{escape(str(src.get('matchedChars', '-')))}</td>"
            "</tr>"
        )
    return (
        '<h4>来源列表</h4><table class="data"><thead><tr><th>来源</th><th>类型</th><th>相似度(%)</th><th>命中字数</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _render_fragments(fragments: list[dict]) -> str:
    if not fragments:
        return '<p class="muted">未发现达到阈值的命中片段。</p>'
    out = ['<div class="fragments">']
    for idx, frag in enumerate(fragments[:60], start=1):
        excerpt = str(frag.get("excerpt") or "")
        title = escape(str(frag.get("sourceTitle") or frag.get("fromDocTitle") or "命中片段"))
        chars = escape(str(frag.get("matchedChars") or ""))
        out.append(
            '<div class="frag">'
            f'<div class="frag-head"><span>#{idx} {title}</span><span class="muted">命中约 {chars} 字</span></div>'
            f'<div class="frag-body">{_highlight(excerpt, frag.get("matchStart"), frag.get("matchEnd"))}</div>'
            "</div>"
        )
    out.append("</div>")
    return "".join(out)


def _render_provider_statuses(statuses: dict) -> str:
    if not isinstance(statuses, dict) or not statuses:
        return ""
    parts = []
    for name, st in statuses.items():
        if not isinstance(st, dict):
            continue
        label = "正常" if st.get("status") in ("ok", "empty") else "失败/不可用"
        extra = f"（{st.get('count', 0)} 条记录）" if st.get("status") in ("ok", "empty") else (f"：{st.get('error') or '不可用'}" if st.get("error") else "")
        parts.append(f"<li>{escape(str(name))}：{label}{escape(extra)}</li>")
    return f'<ul class="plain">{"".join(parts)}</ul>' if parts else ""


def _render_similarity_component(key: str, comp: dict) -> str:
    label = COMPONENT_LABELS[key]
    if not comp or comp.get("status") == "not_selected":
        return ""
    if comp.get("status") == "failed":
        return (
            f'<section class="component"><h2>{escape(label)}</h2>'
            f'<div class="notice bad">该检测项未完成：{escape(str(comp.get("error") or "上游服务不可用"))}。'
            f'如已支付，对应费用将按失败项自动退回。</div></section>'
        )
    header_bits = [f'<span class="badge {_badge_class("high" if (comp.get("similarity") or 0) >= 40 else "medium" if (comp.get("similarity") or 0) >= 15 else "low")}">相似度 {escape(str(comp.get("similarity", 0)))}%</span>']
    if key == "paperpass":
        header_bits.append(f'<span class="muted">模式：{escape(str(comp.get("providerModeLabel") or comp.get("provider") or "-"))}</span>')
        if comp.get("citationRate") is not None:
            header_bits.append(f'<span class="muted">引用率 {escape(str(comp.get("citationRate")))}%</span>')
    if key == "academic":
        header_bits.append(f'<span class="muted">比对记录 {escape(str(comp.get("recordCount", 0)))} 条（仅题录与摘要）</span>')
    if key == "private":
        header_bits.append(f'<span class="muted">库内文档 {escape(str(comp.get("libraryDocCount", 0)))} 篇</span>')
    parts = [f'<section class="component"><h2>{escape(label)}</h2><div class="meta-row">{"".join(header_bits)}</div>']
    if comp.get("note"):
        parts.append(f'<p>{escape(str(comp["note"]))}</p>')
    if key == "academic":
        parts.append(_render_provider_statuses(comp.get("providerStatuses") or {}))
    parts.append(_render_sources(comp.get("sources") or []))
    parts.append("<h4>命中片段</h4>")
    parts.append(_render_fragments(comp.get("fragments") or []))
    if comp.get("disclaimer"):
        parts.append(f'<p class="muted small">{escape(str(comp["disclaimer"]))}</p>')
    parts.append("</section>")
    return "".join(parts)


def _render_aigc_component(comp: dict) -> str:
    if not comp or comp.get("status") == "not_selected":
        return ""
    label = COMPONENT_LABELS["aigc"]
    if comp.get("status") == "failed":
        return (
            f'<section class="component"><h2>{escape(label)}</h2>'
            f'<div class="notice bad">AIGC 预检未完成：{escape(str(comp.get("error") or "服务异常"))}。如已支付，对应费用将自动退回。</div></section>'
        )
    band = str(comp.get("band") or "low")
    score = comp.get("score", 0)
    parts = [
        f'<section class="component"><h2>{escape(label)}</h2>'
        f'<div class="meta-row"><span class="badge {_badge_class(band)}">疑似度 {escape(str(score))} / 100 · {escape(str(comp.get("bandLabel") or ""))}</span>'
        f'<span class="muted">来源：{escape(str(comp.get("providerLabel") or comp.get("provider") or "-"))}</span></div>'
    ]
    if comp.get("summary"):
        parts.append(f'<p>{escape(str(comp["summary"]))}</p>')
    signals = comp.get("signals") or []
    if signals:
        rows = []
        for sig in signals:
            if not isinstance(sig, dict):
                continue
            impact = "可能升高" if sig.get("impact") == "up" else "可能降低"
            rows.append(
                f"<tr><td>{escape(str(sig.get('label') or sig.get('key') or '-'))}</td>"
                f"<td>{escape(impact)}</td><td>{escape(str(sig.get('score', '-')))}</td>"
                f"<td>{escape(str(sig.get('description') or ''))}</td></tr>"
            )
        parts.append(
            '<h4>可解释信号</h4><table class="data"><thead><tr><th>信号</th><th>方向</th><th>分值</th><th>说明</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table>"
        )
    high = comp.get("highRiskParagraphs") or []
    if high:
        parts.append("<h4>建议重点复核的段落</h4>")
        for idx, p in enumerate(high[:5], start=1):
            if not isinstance(p, dict):
                continue
            reasons = "；".join(str(r) for r in (p.get("reasons") or [])[:3])
            parts.append(
                '<div class="frag">'
                f'<div class="frag-head"><span>#{idx} 段落疑似度 {escape(str(p.get("score", "-")))}（{escape(str(p.get("risk") or ""))}）</span></div>'
                f'<div class="frag-body">{escape(str(p.get("excerpt") or ""))}</div>'
                f'<div class="muted small">{escape(reasons)}</div>'
                "</div>"
            )
    suggestions = comp.get("suggestions") or []
    if suggestions:
        parts.append("<h4>辅助改写建议</h4><ul>" + "".join(f"<li>{escape(str(s))}</li>" for s in suggestions) + "</ul>")
    parts.append("</section>")
    return "".join(parts)


def _render_batch_body(full: dict) -> str:
    mode = full.get("mode")
    if mode == "horizontal":
        res = full.get("result") or {}
        docs = res.get("byDoc") or []
        rows = "".join(
            f"<tr><td>{escape(str(d.get('title') or d.get('docId') or '-'))}</td>"
            f"<td>{escape(str(d.get('maxSimilarity', 0)))}%</td>"
            f"<td>{escape(str(d.get('averageSimilarity', 0)))}%</td>"
            f"<td>{escape(str(d.get('topMatchTitle') or '-'))}</td></tr>"
            for d in docs[:200]
            if isinstance(d, dict)
        )
        parts = [
            '<section class="component"><h2>横向互查结果</h2>',
            f'<p>共 {escape(str(res.get("documentCount", len(docs))))} 篇文档、{escape(str(res.get("pairCount", 0)))} 组两两比对，最高相似度 {escape(str(res.get("similarity", 0)))}%。</p>',
            f'<table class="data"><thead><tr><th>文档</th><th>最高相似度</th><th>平均相似度</th><th>最高匹配对象</th></tr></thead><tbody>{rows}</tbody></table>',
        ]
        pairs = res.get("pairs") or []
        for idx, pair in enumerate(pairs[:50], start=1):
            if not isinstance(pair, dict):
                continue
            frags = pair.get("fragments") or []
            if not frags and float(pair.get("similarity") or 0) <= 0:
                continue
            parts.append(
                f'<h3>#{idx} {escape(str(pair.get("docATitle") or ""))} ↔ {escape(str(pair.get("docBTitle") or ""))}'
                f'（双向最大 {escape(str(pair.get("similarity", 0)))}%）</h3>'
            )
            parts.append(_render_fragments(frags))
        parts.append("</section>")
        return "".join(parts)
    docs = full.get("documents") or []
    parts = ['<section class="component"><h2>纵向查重结果（逐篇 vs 自建库）</h2>']
    for idx, d in enumerate(docs[:100], start=1):
        if not isinstance(d, dict):
            continue
        lib = d.get("library") or {}
        parts.append(
            f'<h3>#{idx} {escape(str(d.get("title") or d.get("docId") or ""))}'
            f'<span class="badge {_badge_class("high" if (lib.get("similarity") or 0) >= 40 else "medium" if (lib.get("similarity") or 0) >= 15 else "low")}">相似度 {escape(str(lib.get("similarity", 0)))}%</span></h3>'
        )
        if lib.get("note"):
            parts.append(f'<p>{escape(str(lib["note"]))}</p>')
        parts.append(_render_sources(lib.get("sources") or []))
        parts.append(_render_fragments(lib.get("fragments") or []))
    parts.append("</section>")
    return "".join(parts)


def _report_css() -> str:
    return """
:root{--ink:#172033;--muted:#65708a;--line:#dfe4ee;--bg:#f4f6fb;--card:#fff;--brand:#1f5eff;--ok:#0d8a5a;--warn:#b45309;--bad:#c0392b;--mark:#ffe58a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.75 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif}
.wrap{max-width:1040px;margin:0 auto;padding:28px 20px 64px}
header.top{background:linear-gradient(135deg,#102a6b,#1f5eff);color:#fff;border-radius:18px;padding:28px 30px;margin-bottom:20px}
header.top h1{margin:0 0 6px;font-size:26px;letter-spacing:.5px}header.top p{margin:2px 0;opacity:.9}
.meta{display:flex;flex-wrap:wrap;gap:10px 22px;font-size:13px;opacity:.92;margin-top:12px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin:18px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px}
.card.ok{border-top:4px solid var(--ok)}.card.warn{border-top:4px solid var(--warn)}.card.bad{border-top:4px solid var(--bad)}.card.muted{border-top:4px solid #94a3b8}
.card-label{font-size:13px;color:var(--muted)}.card-value{font-size:26px;font-weight:700;margin:4px 0}.card-sub{font-size:12px;color:var(--muted)}
.section{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:22px 24px;margin:16px 0}
.section h2{font-size:20px;margin:0 0 12px}.component{border-top:1px solid var(--line);padding-top:22px;margin-top:22px}.component:first-of-type{border-top:none;padding-top:0;margin-top:0}
h3{font-size:16px;margin:18px 0 8px}h4{font-size:14px;margin:16px 0 8px;color:#33405c}
.meta-row{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:8px 0}
.badge{display:inline-block;border-radius:999px;padding:2px 12px;font-size:13px;font-weight:600;background:#eef2ff;color:#1f3b99}
.badge.ok{background:#e6f7ef;color:var(--ok)}.badge.warn{background:#fff4e0;color:var(--warn)}.badge.bad{background:#fdecea;color:var(--bad)}.badge.low{background:#e6f7ef;color:var(--ok)}
.muted{color:var(--muted)}.small{font-size:12px}
.notice{border-radius:10px;padding:10px 14px;margin:10px 0;font-size:14px;background:#eef4ff;color:#1c3d8f}.notice.bad{background:#fdecea;color:var(--bad)}
table.data{width:100%;border-collapse:collapse;margin:10px 0;font-size:13px}
table.data th,table.data td{border:1px solid var(--line);padding:7px 9px;text-align:left;vertical-align:top;word-break:break-word}
table.data th{background:#f6f8fc;font-weight:600}
.frag{border:1px solid var(--line);border-radius:10px;margin:10px 0;overflow:hidden}
.frag-head{display:flex;justify-content:space-between;gap:12px;background:#f6f8fc;padding:8px 12px;font-size:13px;font-weight:600}
.frag-body{padding:11px 13px;font-size:14px;line-height:1.85}
mark{background:var(--mark);padding:1px 2px;border-radius:3px}
ul.plain{margin:6px 0;padding-left:20px}
footer{color:var(--muted);font-size:12px;margin-top:22px;text-align:center}
@media print{body{background:#fff}.wrap{max-width:none;padding:0}header.top{border-radius:0}.card,.section,.frag{break-inside:avoid}}
"""


def render_check_html(task: dict, full: dict) -> str:
    kind = task.get("kind") or full.get("kind") or "check"
    summary = summarize_result(kind, full)
    title = "论文检测报告" if kind == "check" else "自建库批量互查报告"
    meta_bits = [
        f"任务编号：{task.get('id', '')}",
        f"生成时间：{full.get('generatedAt') or ''}",
    ]
    if kind == "check":
        meta_bits += [
            f"文件：{task.get('file_name_masked') or '-'}",
            f"字数：{task.get('word_count', 0)}",
            f"检测项：{' / '.join(COMPONENT_LABELS.get(k, k) for k in (full.get('checkTypes') or task.get('check_types') or []))}",
        ]
    else:
        meta_bits += [f"模式：{'横向互查' if full.get('mode') == 'horizontal' else '纵向查重'}", f"文档数：{task.get('document_count', 0)}"]
    cards = []
    if kind == "check":
        if summary.get("paperpassSimilarity") is not None:
            cards.append(_score_card("PaperPass 公共库", f"{summary['paperpassSimilarity']}%", "上游公共库检测", "bad" if summary["paperpassSimilarity"] >= 40 else "warn" if summary["paperpassSimilarity"] >= 15 else "ok"))
        if summary.get("academicSimilarity") is not None:
            cards.append(_score_card("公开学术源", f"{summary['academicSimilarity']}%", "仅比对题录与摘要", "bad" if summary["academicSimilarity"] >= 40 else "warn" if summary["academicSimilarity"] >= 15 else "ok"))
        if summary.get("privateSimilarity") is not None:
            cards.append(_score_card("自建库互查", f"{summary['privateSimilarity']}%", "纵向库内比对", "bad" if summary["privateSimilarity"] >= 40 else "warn" if summary["privateSimilarity"] >= 15 else "ok"))
        if summary.get("aigcScore") is not None:
            band = summary.get("aigcBand") or "low"
            cards.append(_score_card("AIGC 疑似度", f"{summary['aigcScore']}", summary.get("aigcBandLabel") or "", _badge_class(band)))
        cards.append(_score_card("综合风险", summary.get("overallLabel") or "-", f"最高文本相似度 {summary.get('maxSimilarity') if summary.get('maxSimilarity') is not None else '-'}%", _badge_class(summary.get("overallLevel") or "unknown")))
    else:
        cards.append(_score_card("最高相似度", f"{summary.get('maxSimilarity', 0)}%", summary.get("overallLabel") or "", _badge_class(summary.get("overallLevel") or "low")))
        cards.append(_score_card("文档数量", str(summary.get("documentCount", 0)), "横向互查" if summary.get("mode") == "horizontal" else "纵向查重"))
        if summary.get("mode") == "horizontal":
            cards.append(_score_card("较高相似文档对", str(summary.get("pairCount", 0)), summary.get("maxPair") or "未发现明显相似", "warn" if summary.get("pairCount") else "ok"))
        else:
            cards.append(_score_card("命中库文档数", str(summary.get("matchedDocuments", 0)), "至少存在一个命中片段", "warn" if summary.get("matchedDocuments") else "ok"))

    parts = [
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>{escape(BRAND)} · {escape(title)}</title><style>{_report_css()}</style></head><body><div class='wrap'>",
        f"<header class='top'><h1>{escape(BRAND)} · {escape(title)}</h1>"
        f"<p>论文一站式排版 · 查重预检 · AIGC 预检 · 辅助改写</p>"
        f"<div class='meta'>{''.join(f'<span>{escape(b)}</span>' for b in meta_bits)}</div></header>",
        f"<div class='cards'>{''.join(cards)}</div>",
    ]

    refund = full.get("refund") or {}
    if refund.get("amountCents"):
        parts.append(
            f"<div class='notice'>部分检测项未完成，已按失败项发起自动退款：¥{refund.get('amountCents', 0) / 100:.2f}"
            f"（{escape(str(refund.get('reason') or ''))}，状态：{escape(str(refund.get('status') or '-'))}）。</div>"
        )

    failed = summary.get("failedComponents") or []
    if failed:
        parts.append("<div class='notice bad'>未完成检测项：" + "、".join(COMPONENT_LABELS.get(k, k) for k in failed) + "，详情见各检测项说明。</div>")

    if kind == "check":
        for key in ("paperpass", "academic", "private"):
            comp_html = _render_similarity_component(key, full.get(key) or {})
            if comp_html:
                parts.append(comp_html)
        aigc_html = _render_aigc_component(full.get("aigc") or {})
        if aigc_html:
            parts.append(aigc_html)
    else:
        parts.append(_render_batch_body(full))

    disclaimers = list(dict.fromkeys(STANDARD_DISCLAIMERS + list(full.get("disclaimers") or [])))
    parts.append("<section class='section'><h2>声明与使用边界</h2><ul>" + "".join(f"<li>{escape(str(d))}</li>" for d in disclaimers) + "</ul></section>")
    parts.append(f"<footer>{escape(BRAND)} · 本报告由系统自动生成，仅用于提交前自查参考</footer></div></body></html>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# Markdown / PDF
# ---------------------------------------------------------------------------


def _md_fragments(fragments: list[dict]) -> list[str]:
    if not fragments:
        return ["- 未发现达到阈值的命中片段。"]
    lines = []
    for idx, frag in enumerate(fragments[:40], start=1):
        excerpt = str(frag.get("excerpt") or "").replace("\n", " ")
        try:
            s = max(0, min(len(excerpt), int(frag.get("matchStart"))))
            e = max(s, min(len(excerpt), int(frag.get("matchEnd"))))
        except (TypeError, ValueError):
            s, e = 0, 0
        marked = excerpt[:s] + "**" + excerpt[s:e] + "**" + excerpt[e:] if e > s else excerpt
        lines.append(f"{idx}. [{frag.get('sourceTitle') or frag.get('fromDocTitle') or '来源'}] {marked}（命中约 {frag.get('matchedChars', '')} 字）")
    return lines


def render_check_md(task: dict, full: dict) -> str:
    kind = task.get("kind") or full.get("kind") or "check"
    summary = summarize_result(kind, full)
    title = "论文检测报告" if kind == "check" else "自建库批量互查报告"
    lines = [f"# {BRAND} · {title}", ""]
    lines.append(f"- 任务编号：`{task.get('id', '')}`")
    lines.append(f"- 生成时间：{full.get('generatedAt') or ''}")
    if kind == "check":
        lines.append(f"- 文件：{task.get('file_name_masked') or '-'}（{task.get('word_count', 0)} 字）")
    lines.append("")
    lines.append("## 指标摘要")
    lines.append("")
    if kind == "check":
        lines.append(f"- 综合风险：{summary.get('overallLabel')}")
        if summary.get("paperpassSimilarity") is not None:
            lines.append(f"- PaperPass 公共库相似度：{summary['paperpassSimilarity']}%")
        if summary.get("academicSimilarity") is not None:
            lines.append(f"- 公开学术源相似度：{summary['academicSimilarity']}%（仅题录与摘要）")
        if summary.get("privateSimilarity") is not None:
            lines.append(f"- 自建库相似度：{summary['privateSimilarity']}%")
        if summary.get("aigcScore") is not None:
            lines.append(f"- AIGC 疑似度：{summary['aigcScore']} / 100（{summary.get('aigcBandLabel') or ''}）")
        lines.append("")
        for key in ("paperpass", "academic", "private"):
            comp = full.get(key) or {}
            if not comp or comp.get("status") == "not_selected":
                continue
            lines.append(f"## {COMPONENT_LABELS[key]}")
            lines.append("")
            if comp.get("status") == "failed":
                lines += [f"> 未完成：{comp.get('error') or '服务不可用'}（对应费用自动退回）", ""]
                continue
            lines.append(f"- 相似度：{comp.get('similarity', 0)}%")
            if comp.get("note"):
                lines.append(f"- 说明：{comp.get('note')}")
            if comp.get("sources"):
                lines.append("- 来源：")
                for src in comp["sources"][:20]:
                    lines.append(f"  - {src.get('title')}（{src.get('sourceType', '-')}，{src.get('similarity', '-')}%，命中 {src.get('matchedChars', '-')} 字）")
            lines.append("")
            lines.append("**命中片段：**")
            lines.append("")
            lines.extend(_md_fragments(comp.get("fragments") or []))
            lines.append("")
        aigc = full.get("aigc") or {}
        if aigc and aigc.get("status") != "not_selected":
            lines.append(f"## {COMPONENT_LABELS['aigc']}")
            lines.append("")
            if aigc.get("status") == "failed":
                lines.append(f"> 未完成：{aigc.get('error') or '服务异常'}")
            else:
                lines.append(f"- 疑似度：{aigc.get('score', 0)} / 100（{aigc.get('bandLabel', '')}，来源：{aigc.get('providerLabel', '-')}）")
                lines.append(f"- 摘要：{aigc.get('summary', '')}")
                for sig in (aigc.get("signals") or [])[:10]:
                    if isinstance(sig, dict):
                        lines.append(f"  - {sig.get('label', '')}：{sig.get('description', '')}（分值 {sig.get('score', '-')}）")
                if aigc.get("suggestions"):
                    lines.append("- 建议：")
                    for s in aigc["suggestions"][:6]:
                        lines.append(f"  - {s}")
            lines.append("")
    else:
        lines.append(f"- 模式：{'横向互查' if full.get('mode') == 'horizontal' else '纵向查重'}")
        lines.append(f"- 最高相似度：{summary.get('maxSimilarity', 0)}%（{summary.get('overallLabel', '')}）")
        lines.append(f"- 文档数量：{summary.get('documentCount', 0)}")
        lines.append("")
        if full.get("mode") == "horizontal":
            res = full.get("result") or {}
            lines.append("## 逐篇结果")
            lines.append("")
            lines.append("| 文档 | 最高相似度 | 平均相似度 | 最高匹配对象 |")
            lines.append("| --- | --- | --- | --- |")
            for d in (res.get("byDoc") or [])[:100]:
                lines.append(f"| {d.get('title', '')} | {d.get('maxSimilarity', 0)}% | {d.get('averageSimilarity', 0)}% | {d.get('topMatchTitle', '')} |")
            lines.append("")
            lines.append("## 相似文档对")
            lines.append("")
            for idx, pair in enumerate((res.get("pairs") or [])[:40], start=1):
                lines.append(f"### {idx}. {pair.get('docATitle', '')} ↔ {pair.get('docBTitle', '')}（{pair.get('similarity', 0)}%）")
                lines.append("")
                lines.extend(_md_fragments(pair.get("fragments") or []))
                lines.append("")
        else:
            lines.append("## 逐篇纵向查重结果")
            lines.append("")
            for idx, d in enumerate((full.get("documents") or [])[:80], start=1):
                lib = d.get("library") or {}
                lines.append(f"### {idx}. {d.get('title', d.get('docId', ''))}（相似度 {lib.get('similarity', 0)}%）")
                lines.append("")
                if lib.get("note"):
                    lines.append(f"- 说明：{lib.get('note')}")
                lines.extend(_md_fragments(lib.get("fragments") or []))
                lines.append("")
    lines.append("## 声明")
    lines.append("")
    for d in list(dict.fromkeys(STANDARD_DISCLAIMERS + list(full.get("disclaimers") or []))):
        lines.append(f"- {d}")
    return "\n".join(lines) + "\n"


def render_check_pdf(task: dict, full: dict) -> bytes:
    """使用 ReportLab 内置 Unicode CID 字体 STSong-Light 生成中文 PDF（无需外部字体文件）。"""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    font_name = "STSong-Light"
    try:
        pdfmetrics.getFont(font_name)
    except KeyError:
        pdfmetrics.registerFont(UnicodeCIDFont(font_name))

    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=36, rightMargin=36, topMargin=40, bottomMargin=40, title="PaperForge 论文工坊检测报告", author=BRAND)
    styles = {
        "title": ParagraphStyle("pf_title", fontName=font_name, fontSize=18, leading=26, spaceAfter=6, textColor=colors.HexColor("#102a6b")),
        "sub": ParagraphStyle("pf_sub", fontName=font_name, fontSize=9, leading=14, textColor=colors.HexColor("#5b6780")),
        "h2": ParagraphStyle("pf_h2", fontName=font_name, fontSize=13, leading=19, spaceBefore=10, spaceAfter=5, textColor=colors.HexColor("#102a6b")),
        "h3": ParagraphStyle("pf_h3", fontName=font_name, fontSize=10.5, leading=15, spaceBefore=7, spaceAfter=3),
        "body": ParagraphStyle("pf_body", fontName=font_name, fontSize=9.5, leading=15, spaceAfter=4),
        "small": ParagraphStyle("pf_small", fontName=font_name, fontSize=8, leading=12, textColor=colors.HexColor("#5b6780")),
        "cell": ParagraphStyle("pf_cell", fontName=font_name, fontSize=8, leading=12, wordWrap="CJK"),
    }

    def P(text: Any, style: str = "body") -> Paragraph:
        safe = escape(str(text or "")).replace("\n", "<br/>")
        return Paragraph(safe, styles[style])

    story: list[Any] = []
    kind = task.get("kind") or full.get("kind") or "check"
    title = "论文检测报告" if kind == "check" else "自建库批量互查报告"
    summary = summarize_result(kind, full)
    story.append(P(f"{BRAND} · {title}", "title"))
    story.append(P(f"任务编号：{task.get('id', '')}　生成时间：{full.get('generatedAt') or ''}", "sub"))
    if kind == "check":
        story.append(P(f"文件：{task.get('file_name_masked') or '-'}　字数：{task.get('word_count', 0)}", "sub"))
    story.append(Spacer(1, 8))

    story.append(P("一、指标摘要", "h2"))
    rows = [["指标", "数值", "说明"]]
    if kind == "check":
        if summary.get("paperpassSimilarity") is not None:
            rows.append(["PaperPass 公共库", f"{summary['paperpassSimilarity']}%", "上游公共库检测"])
        if summary.get("academicSimilarity") is not None:
            rows.append(["公开学术源", f"{summary['academicSimilarity']}%", "仅比对题录与摘要"])
        if summary.get("privateSimilarity") is not None:
            rows.append(["自建库互查", f"{summary['privateSimilarity']}%", "纵向库内比对"])
        if summary.get("aigcScore") is not None:
            rows.append(["AIGC 疑似度", f"{summary['aigcScore']} / 100", str(summary.get("aigcBandLabel") or "")])
        rows.append(["综合风险", str(summary.get("overallLabel")), f"最高文本相似度 {summary.get('maxSimilarity') if summary.get('maxSimilarity') is not None else '-'}%"])
    else:
        rows.append(["最高相似度", f"{summary.get('maxSimilarity', 0)}%", str(summary.get("overallLabel") or "")])
        rows.append(["文档数量", str(summary.get("documentCount", 0)), "横向互查" if summary.get("mode") == "horizontal" else "纵向查重"])
    table_data = [[P(c, "cell") for c in row] for row in rows]
    tbl = Table(table_data, colWidths=[130, 120, doc.width - 250], repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2fb")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d2e3")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(tbl)
    story.append(Spacer(1, 6))

    refund = full.get("refund") or {}
    if refund.get("amountCents"):
        story.append(P(f"部分检测项未完成，已按失败项自动退款 ¥{refund.get('amountCents', 0) / 100:.2f}（{refund.get('reason') or ''}）。", "body"))

    story.append(P("二、检测详情", "h2"))
    if kind == "check":
        for key in ("paperpass", "academic", "private"):
            comp = full.get(key) or {}
            if not comp or comp.get("status") == "not_selected":
                continue
            story.append(P(COMPONENT_LABELS[key], "h3"))
            if comp.get("status") == "failed":
                story.append(P(f"未完成：{comp.get('error') or '上游不可用'}（对应费用自动退回）", "body"))
                continue
            story.append(P(f"相似度：{comp.get('similarity', 0)}%　{comp.get('note') or ''}", "body"))
            if comp.get("providerModeLabel"):
                story.append(P(f"检测模式：{comp.get('providerModeLabel')}", "small"))
            for src in (comp.get("sources") or [])[:12]:
                story.append(P(f"• {src.get('title')}（{src.get('sourceType', '-')}，{src.get('similarity', '-')}%，命中 {src.get('matchedChars', '-')} 字）", "body"))
            for idx, frag in enumerate((comp.get("fragments") or [])[:12], start=1):
                excerpt = str(frag.get("excerpt") or "").replace("\n", " ")
                try:
                    s = max(0, min(len(excerpt), int(frag.get("matchStart"))))
                    e = max(s, min(len(excerpt), int(frag.get("matchEnd"))))
                except (TypeError, ValueError):
                    s, e = 0, 0
                marked = escape(excerpt[:s]) + (f'<font color="#b45309">{escape(excerpt[s:e])}</font>' if e > s else "") + escape(excerpt[e:])
                story.append(Paragraph(f"#{idx} {escape(str(frag.get('sourceTitle') or ''))}：{marked}", styles["body"]))
        aigc = full.get("aigc") or {}
        if aigc and aigc.get("status") != "not_selected":
            story.append(P(COMPONENT_LABELS["aigc"], "h3"))
            if aigc.get("status") == "failed":
                story.append(P(f"未完成：{aigc.get('error') or '服务异常'}", "body"))
            else:
                story.append(P(f"疑似度：{aigc.get('score', 0)} / 100（{aigc.get('bandLabel', '')}，来源：{aigc.get('providerLabel', '-')}）", "body"))
                story.append(P(aigc.get("summary") or "", "body"))
                for p in (aigc.get("highRiskParagraphs") or [])[:5]:
                    if isinstance(p, dict):
                        story.append(P(f"• 段落疑似度 {p.get('score', '-')}（{p.get('risk', '')}）：{p.get('excerpt', '')}", "body"))
    else:
        if full.get("mode") == "horizontal":
            res = full.get("result") or {}
            story.append(P("横向互查：逐篇结果", "h3"))
            for d in (res.get("byDoc") or [])[:60]:
                story.append(P(f"• {d.get('title')}：最高 {d.get('maxSimilarity', 0)}%，平均 {d.get('averageSimilarity', 0)}%，最高匹配 {d.get('topMatchTitle') or '-'}", "body"))
            story.append(P("相似文档对", "h3"))
            for idx, pair in enumerate((res.get("pairs") or [])[:20], start=1):
                story.append(P(f"#{idx} {pair.get('docATitle')} ↔ {pair.get('docBTitle')}：{pair.get('similarity', 0)}%", "body"))
                for frag in (pair.get("fragments") or [])[:3]:
                    story.append(P(f"　　{frag.get('excerpt', '')[:160]}", "small"))
        else:
            for idx, d in enumerate((full.get("documents") or [])[:60], start=1):
                lib = d.get("library") or {}
                story.append(P(f"#{idx} {d.get('title', d.get('docId', ''))}：相似度 {lib.get('similarity', 0)}%", "h3"))
                for frag in (lib.get("fragments") or [])[:5]:
                    story.append(P(f"　　{frag.get('excerpt', '')[:160]}", "small"))

    story.append(Spacer(1, 8))
    story.append(P("三、声明与使用边界", "h2"))
    for d in list(dict.fromkeys(STANDARD_DISCLAIMERS + list(full.get("disclaimers") or []))):
        story.append(P(f"• {d}", "small"))
    doc.build(story)
    return buf.getvalue()