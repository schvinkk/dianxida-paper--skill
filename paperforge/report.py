"""检测报告生成：摘要、HTML / Markdown / PDF / Word 导出（全部离线，自包含样式）。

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


# ---------------------------------------------------------------------------
# Word (.docx) 报告：可编辑、可打印，适合学生存档与教师归档
# ---------------------------------------------------------------------------
def _docx_set_style_font(style, name: str = "Microsoft YaHei", size: float | None = None, bold: bool | None = None, color: str | None = None) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    style.font.name = name
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:ascii"), name)
    rfonts.set(qn("w:hAnsi"), name)
    rfonts.set(qn("w:eastAsia"), name)
    if size is not None:
        style.font.size = Pt(size)
    if bold is not None:
        style.font.bold = bold
    if color:
        style.font.color.rgb = RGBColor.from_string(color)


def _docx_add_field(paragraph, instr: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    run = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr_el = OxmlElement("w:instrText")
    instr_el.set(qn("xml:space"), "preserve")
    instr_el.text = f" {instr} "
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr_el)
    run._r.append(fld_end)


def _docx_add_kv_table(doc, rows: list[tuple[str, str, str]], widths: tuple[float, float, float] | None = None):
    from docx.shared import Cm

    table = doc.add_table(rows=1, cols=3)
    table.style = "Table Grid"
    table.autofit = False
    headers = ("指标", "数值", "说明")
    hdr = table.rows[0].cells
    for idx, text in enumerate(headers):
        hdr[idx].text = ""
        run = hdr[idx].paragraphs[0].add_run(text)
        run.bold = True
        run.font.size = None
    for row in rows:
        cells = table.add_row().cells
        for idx, text in enumerate(row):
            cells[idx].text = str(text or "")
    if widths:
        for row in table.rows:
            for idx, w in enumerate(widths):
                row.cells[idx].width = Cm(w)
    return table


def _docx_add_heading(doc, text: str, level: int = 1):
    p = doc.add_heading(text, level=level)
    return p


def _docx_add_fragment(doc, idx: int, frag: dict) -> None:
    from docx.enum.text import WD_COLOR_INDEX
    from docx.shared import RGBColor

    title = str(frag.get("sourceTitle") or frag.get("fromDocTitle") or frag.get("title") or "命中片段")
    meta_parts = []
    if frag.get("matchedChars") not in (None, ""):
        meta_parts.append(f"命中约 {frag.get('matchedChars')} 字")
    if frag.get("similarity") not in (None, ""):
        meta_parts.append(f"相似度 {frag.get('similarity')}%")
    p = doc.add_paragraph()
    r0 = p.add_run(f"#{idx} {title}")
    r0.bold = True
    if meta_parts:
        rm = p.add_run("　" + " · ".join(meta_parts))
        rm.font.size = None
        rm.font.color.rgb = RGBColor(0x5B, 0x67, 0x80)
    excerpt = str(frag.get("excerpt") or "")
    try:
        start = max(0, min(len(excerpt), int(frag.get("matchStart"))))
        end = max(start, min(len(excerpt), int(frag.get("matchEnd"))))
    except (TypeError, ValueError):
        start, end = 0, 0
    body = doc.add_paragraph()
    if end > start:
        body.add_run(excerpt[:start])
        hit = body.add_run(excerpt[start:end])
        hit.bold = True
        hit.font.highlight_color = WD_COLOR_INDEX.YELLOW
        hit.font.color.rgb = RGBColor(0x92, 0x40, 0x0E)
        body.add_run(excerpt[end:])
    else:
        body.add_run(excerpt)


def _docx_add_component(doc, label: str, comp: dict) -> None:
    from docx.shared import RGBColor

    _docx_add_heading(doc, label, level=2)
    status = comp.get("status")
    if status in ("failed", "error"):
        p = doc.add_paragraph()
        run = p.add_run(f"未完成：{comp.get('error') or '上游服务不可用'}（如已支付，对应费用按失败项自动退回）")
        run.font.color.rgb = RGBColor(0xB4, 0x23, 0x18)
        return
    sim = comp.get("similarity")
    bits = []
    if sim is not None:
        bits.append(f"相似度 {sim}%")
    for key in ("providerModeLabel", "citationRate"):
        if comp.get(key) not in (None, ""):
            bits.append(f"{'引用率 ' if key == 'citationRate' else ''}{comp.get(key)}{'%' if key == 'citationRate' else ''}")
    if comp.get("recordCount") is not None and "academic" in str(comp.get("provider", "")):
        bits.append(f"比对记录 {comp.get('recordCount')} 条（仅题录与摘要）")
    if comp.get("libraryDocCount") is not None:
        bits.append(f"库内文档 {comp.get('libraryDocCount')} 篇")
    if bits:
        p = doc.add_paragraph()
        p.add_run("　".join(bits)).bold = True
    if comp.get("note"):
        doc.add_paragraph(str(comp.get("note")))

    sources = comp.get("sources") or []
    if sources:
        _docx_add_heading(doc, f"来源列表（{len(sources)}）", level=3)
        table = doc.add_table(rows=1, cols=4)
        table.style = "Table Grid"
        for idx, text in enumerate(("来源", "类型", "相似度", "命中字数")):
            cell = table.rows[0].cells[idx]
            cell.text = ""
            run = cell.paragraphs[0].add_run(text)
            run.bold = True
        for src in sources[:30]:
            cells = table.add_row().cells
            cells[0].text = str(src.get("title") or "未命名来源")
            cells[1].text = str(src.get("sourceType") or "—")
            cells[2].text = f"{src.get('similarity')}%" if src.get("similarity") is not None else "—"
            cells[3].text = str(src.get("matchedChars") if src.get("matchedChars") is not None else "—")
        if len(sources) > 30:
            doc.add_paragraph(f"仅展示前 30 条来源，完整列表见 JSON 导出或 Web 报告。")

    fragments = comp.get("fragments") or []
    _docx_add_heading(doc, f"命中片段（{len(fragments)}）", level=3)
    if not fragments:
        doc.add_paragraph("未发现达到阈值的命中片段。")
    else:
        for idx, frag in enumerate(fragments[:25], start=1):
            if isinstance(frag, dict):
                _docx_add_fragment(doc, idx, frag)
        if len(fragments) > 25:
            doc.add_paragraph(f"仅展示前 25 条命中片段，完整片段见 JSON 导出或 Web 报告。")
    if comp.get("disclaimer"):
        p = doc.add_paragraph()
        run = p.add_run(str(comp.get("disclaimer")))
        run.font.color.rgb = RGBColor(0x5B, 0x67, 0x80)


def _docx_add_aigc(doc, aigc: dict) -> None:
    from docx.shared import RGBColor

    _docx_add_heading(doc, COMPONENT_LABELS["aigc"], level=2)
    if aigc.get("status") in ("failed", "error"):
        p = doc.add_paragraph()
        run = p.add_run(f"未完成：{aigc.get('error') or '服务异常'}")
        run.font.color.rgb = RGBColor(0xB4, 0x23, 0x18)
        return
    p = doc.add_paragraph()
    p.add_run(f"疑似度：{aigc.get('score', 0)} / 100（{aigc.get('bandLabel', '')}）").bold = True
    doc.add_paragraph(f"检测来源：{aigc.get('providerLabel') or aigc.get('provider') or '本地启发式'}" + ("（外部服务不可用，已回退本地）" if aigc.get("fallback") else ""))
    if aigc.get("summary"):
        doc.add_paragraph(str(aigc.get("summary")))
    signals = aigc.get("signals") or []
    if signals:
        _docx_add_heading(doc, "可解释信号", level=3)
        table = doc.add_table(rows=1, cols=4)
        table.style = "Table Grid"
        for idx, text in enumerate(("信号", "方向", "分值", "说明")):
            cell = table.rows[0].cells[idx]
            cell.text = ""
            cell.paragraphs[0].add_run(text).bold = True
        for sig in signals[:12]:
            if not isinstance(sig, dict):
                continue
            cells = table.add_row().cells
            cells[0].text = str(sig.get("label") or sig.get("key") or "—")
            cells[1].text = "可能升高" if sig.get("impact") == "up" else "可能降低"
            cells[2].text = str(sig.get("score") if sig.get("score") is not None else "—")
            cells[3].text = str(sig.get("description") or "")
    paragraphs = aigc.get("highRiskParagraphs") or []
    if paragraphs:
        _docx_add_heading(doc, "建议重点复核的段落", level=3)
        for idx, para in enumerate(paragraphs[:8], start=1):
            if not isinstance(para, dict):
                continue
            p = doc.add_paragraph()
            p.add_run(f"#{idx} 段落疑似度 {para.get('score', '-')}（{para.get('risk', '')}）").bold = True
            doc.add_paragraph(str(para.get("excerpt") or ""))
            reasons = [str(r) for r in (para.get("reasons") or [])[:4]]
            if reasons:
                doc.add_paragraph("原因：" + "；".join(reasons))
            suggestions = [str(s) for s in (para.get("suggestions") or [])[:3]]
            if suggestions:
                doc.add_paragraph("建议：" + "；".join(suggestions))
    suggestions = aigc.get("suggestions") or []
    if suggestions:
        _docx_add_heading(doc, "辅助改写建议", level=3)
        for s in suggestions[:8]:
            doc.add_paragraph(str(s), style="List Bullet")
    p = doc.add_paragraph()
    run = p.add_run("AIGC 预检为写作风格自检参考，不构成任何第三方检测结论，也不承诺降低任何平台的 AIGC 检测比例。")
    run.font.color.rgb = RGBColor(0x5B, 0x67, 0x80)


def _docx_add_batch(doc, task: dict, full: dict, summary: dict) -> None:
    from docx.shared import RGBColor

    _docx_add_heading(doc, "一、指标摘要", level=1)
    _docx_add_kv_table(
        doc,
        [
            ("模式", "横向互查" if full.get("mode") == "horizontal" else "纵向查重", "自建库批量互查"),
            ("最高相似度", f"{summary.get('maxSimilarity', 0)}%", str(summary.get("overallLabel") or "")),
            ("文档数量", str(summary.get("documentCount", 0)), "本次参与比对的文档数"),
        ],
        widths=(3.6, 4.6, 8.2),
    )
    _docx_add_heading(doc, "二、互查详情", level=1)
    if full.get("mode") == "horizontal":
        res = full.get("result") or {}
        by_doc = res.get("byDoc") or []
        _docx_add_heading(doc, f"逐篇结果（{len(by_doc)}）", level=2)
        table = doc.add_table(rows=1, cols=4)
        table.style = "Table Grid"
        for idx, text in enumerate(("文档", "最高相似度", "平均相似度", "最高匹配对象")):
            cell = table.rows[0].cells[idx]
            cell.text = ""
            cell.paragraphs[0].add_run(text).bold = True
        for d in by_doc[:80]:
            cells = table.add_row().cells
            cells[0].text = str(d.get("title") or "")
            cells[1].text = f"{d.get('maxSimilarity', 0)}%"
            cells[2].text = f"{d.get('averageSimilarity', 0)}%"
            cells[3].text = str(d.get("topMatchTitle") or "—")
        pairs = res.get("pairs") or []
        _docx_add_heading(doc, f"相似文档对（{len(pairs)}）", level=2)
        shown = 0
        for pair in pairs[:20]:
            if _num(pair.get("similarity")) == 0 and not pair.get("fragments"):
                continue
            shown += 1
            _docx_add_heading(doc, f"{shown}. {pair.get('docATitle') or '文档 A'} ↔ {pair.get('docBTitle') or '文档 B'}（{pair.get('similarity', 0)}%）", level=3)
            frags = pair.get("fragments") or []
            if not frags:
                doc.add_paragraph("未发现达到阈值的命中片段。")
            for idx, frag in enumerate(frags[:10], start=1):
                if isinstance(frag, dict):
                    _docx_add_fragment(doc, idx, frag)
        if not shown:
            doc.add_paragraph("未发现达到阈值的两两相似片段。")
    else:
        docs = full.get("documents") or []
        for idx, d in enumerate(docs[:50], start=1):
            lib = d.get("library") or {}
            _docx_add_heading(doc, f"{idx}. {d.get('title') or d.get('docId') or '未命名文档'}（相似度 {lib.get('similarity', 0)}%）", level=2)
            if lib.get("note"):
                doc.add_paragraph(str(lib.get("note")))
            frags = lib.get("fragments") or []
            if not frags:
                doc.add_paragraph("未发现达到阈值的命中片段。")
            for fidx, frag in enumerate(frags[:10], start=1):
                if isinstance(frag, dict):
                    _docx_add_fragment(doc, fidx, frag)
        if len(docs) > 50:
            doc.add_paragraph("仅展示前 50 篇文档，完整结果见 JSON 导出或 Web 报告。")


def render_check_docx(task: dict, full: dict) -> bytes:
    """生成可编辑的 Word (.docx) 检测报告；不依赖任何外部模板或字体文件。"""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    section = doc.sections[0]
    section.top_margin = Cm(2.2)
    section.bottom_margin = Cm(2.2)
    section.left_margin = Cm(2.3)
    section.right_margin = Cm(2.3)

    # 页面字体与基础样式
    for style_name in ("Normal", "Heading 1", "Heading 2", "Heading 3", "List Bullet"):
        try:
            st = doc.styles[style_name]
        except KeyError:
            continue
        if style_name == "Normal":
            _docx_set_style_font(st, size=10.5, color="1F2937")
        elif style_name == "Heading 1":
            _docx_set_style_font(st, size=15, bold=True, color="102A6B")
        elif style_name == "Heading 2":
            _docx_set_style_font(st, size=12.5, bold=True, color="102A6B")
        elif style_name == "Heading 3":
            _docx_set_style_font(st, size=11, bold=True, color="334155")
        else:
            _docx_set_style_font(st, size=10.5, color="1F2937")
    paragraph_format = doc.styles["Normal"].paragraph_format
    paragraph_format.line_spacing = 1.35
    paragraph_format.space_after = Pt(4)

    # 页脚：品牌 + 页码
    footer = section.footer
    fp = footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fr = fp.add_run(f"{BRAND} · 检测报告　第 ")
    fr.font.size = Pt(8)
    fr.font.color.rgb = RGBColor(0x5B, 0x67, 0x80)
    _docx_add_field(fp, "PAGE")
    fr2 = fp.add_run(" 页 / 共 ")
    fr2.font.size = Pt(8)
    fr2.font.color.rgb = RGBColor(0x5B, 0x67, 0x80)
    _docx_add_field(fp, "NUMPAGES")
    fr3 = fp.add_run(" 页")
    fr3.font.size = Pt(8)
    fr3.font.color.rgb = RGBColor(0x5B, 0x67, 0x80)

    kind = task.get("kind") or full.get("kind") or "check"
    title = "论文检测报告" if kind == "check" else "自建库批量互查报告"
    summary = summarize_result(kind, full)

    # 封面标题区
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(f"{BRAND} · {title}")
    run.bold = True
    run.font.size = Pt(20)
    run.font.color.rgb = RGBColor(0x10, 0x2A, 0x6B)
    p2 = doc.add_paragraph()
    p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    meta_bits = [f"任务编号：{task.get('id', '-')}", f"生成时间：{full.get('generatedAt') or '-'}"]
    if kind == "check":
        meta_bits.append(f"文件：{task.get('file_name_masked') or '-'}（{task.get('word_count', 0)} 字）")
    run2 = p2.add_run("　|　".join(meta_bits))
    run2.font.size = Pt(9)
    run2.font.color.rgb = RGBColor(0x5B, 0x67, 0x80)
    doc.add_paragraph()

    if kind == "check":
        _docx_add_heading(doc, "一、指标摘要", level=1)
        rows: list[tuple[str, str, str]] = []
        if summary.get("paperpassSimilarity") is not None:
            rows.append(("PaperPass 公共库", f"{summary['paperpassSimilarity']}%", "上游公共库检测"))
        if summary.get("academicSimilarity") is not None:
            rows.append(("公开学术源", f"{summary['academicSimilarity']}%", "仅比对题录与摘要"))
        if summary.get("privateSimilarity") is not None:
            rows.append(("自建库互查", f"{summary['privateSimilarity']}%", "纵向库内比对"))
        if summary.get("aigcScore") is not None:
            rows.append(("AIGC 疑似度", f"{summary['aigcScore']} / 100", str(summary.get("aigcBandLabel") or "")))
        max_sim = summary.get("maxSimilarity")
        rows.append(("综合风险", str(summary.get("overallLabel")), f"最高文本相似度 {max_sim if max_sim is not None else '-'}%"))
        _docx_add_kv_table(doc, rows, widths=(3.6, 4.6, 8.2))
        refund = full.get("refund") or {}
        if refund.get("amountCents"):
            p_ref = doc.add_paragraph()
            rr = p_ref.add_run(f"部分检测项未完成，已按失败项自动退款 ¥{refund.get('amountCents', 0) / 100:.2f}（{refund.get('reason') or ''}）。")
            rr.font.color.rgb = RGBColor(0xB4, 0x53, 0x09)
        _docx_add_heading(doc, "二、检测详情", level=1)
        for key in ("paperpass", "academic", "private"):
            comp = full.get(key) or {}
            if not comp or comp.get("status") == "not_selected":
                continue
            _docx_add_component(doc, COMPONENT_LABELS[key], comp)
        aigc = full.get("aigc") or {}
        if aigc and aigc.get("status") != "not_selected":
            _docx_add_aigc(doc, aigc)
    else:
        _docx_add_batch(doc, task, full, summary)
    _docx_add_heading(doc, "三、声明与使用边界", level=1)
    for d in list(dict.fromkeys(STANDARD_DISCLAIMERS + list(full.get("disclaimers") or []))):
        doc.add_paragraph(str(d), style="List Bullet")

    # 文档属性
    doc.core_properties.title = f"{BRAND} · {title}"
    doc.core_properties.author = BRAND
    doc.core_properties.subject = "论文检测与自查参考报告"
    doc.core_properties.comments = "本报告不包含论文全文，仅包含指标摘要与命中片段摘录。"

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()