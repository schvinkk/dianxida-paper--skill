"""AIGC 疑似率预检（本地可解释启发式）+ 可选外部检测接口。

重要声明：
- 本模块输出的是文本风格特征参考分，不是任何官方 AIGC 检测结论，也不保证与第三方结果一致。
- 不提供“保证降低 AI 率/保证通过检测”的能力；改写模块仅提供辅助表达建议。
"""
from __future__ import annotations

import math
import os
import re
from typing import Any

import httpx

_TEMPLATE_PATTERNS: list[tuple[str, str, float]] = [
    (r"随着[^，。；\n]{1,24}的(?:快速)?(?:发展|进步|普及|推进)", "“随着……的发展”式开头", 2.5),
    (r"综上所述", "“综上所述”过渡句", 2.0),
    (r"总而言之", "“总而言之”总结句", 2.2),
    (r"由此可见", "“由此可见”推断句", 1.8),
    (r"值得注意的是", "“值得注意的是”提示句", 1.6),
    (r"首先.{0,60}其次.{0,60}(?:最后|再次)", "“首先—其次—最后”模板结构", 4.0),
    (r"一方面.{0,70}另一方面", "“一方面—另一方面”对举结构", 2.8),
    (r"不仅.{0,40}(?:而且|更是|还).{0,50}", "“不仅……而且/更是”递进套式", 1.8),
    (r"(?:本文将|本章将|本节将).{0,30}(?:探讨|分析|研究|介绍)", "“本文将……”式预告句", 2.2),
    (r"在当今社会|在现代社会|随着时代的变迁", "宏大背景铺垫", 2.5),
    (r"具有重要的(?:理论意义|现实意义|实践意义)", "空泛意义拔高", 2.2),
    (r"为[^，。]{1,20}提供了(?:新的)?(?:思路|参考|借鉴|启示)", "空泛价值陈述", 1.6),
    (r"赋能|抓手|闭环|底层逻辑|多维度|全方位|深度融合|持续发力", "抽象黑话/套话", 1.5),
    (r"显著(?:提升|提高|改善|增强)|至关重要|不可忽视|日益凸显", "高频评价性副词", 1.0),
]

_AI_LEXICON = [
    "深度探讨", "全面剖析", "系统梳理", "有效提升", "重要意义", "核心要素",
    "关键路径", "协同发展", "多元融合", "创新驱动", "高质量发展", "时代背景",
]

_EVIDENCE_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*(?:%|％|倍|mg|kg|ml|mL|℃|cm|mm|km|s|min|h|元|篇|人|例|组|次))|"
    r"(?:(?:19|20)\d{2}\s*年)|"
    r"(?:\[\d+\]|［\d+］|[（(][^（）()]{0,24}(?:19|20)\d{2}[^（）()]{0,12}[）)])"
)
_FIRST_PERSON_RE = re.compile(r"我们|本人|笔者|本实验|本次实验|实验数据|调研发现|问卷显示")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_SENT_SPLIT_RE = re.compile(r"[。！？!?；;]+\s*|\n+")
_AI_PHRASE_RE = re.compile(r"不仅.{0,40}而且|一方面.{0,70}另一方面|首先.{0,60}其次|综上所述|由此可见|随着.{0,24}的发展")
_CONNECTOR_RE = re.compile(
    r"首先|其次|再次|最后|此外|同时|然而|因此|综上|总而言之|由此可见|值得注意的是|"
    r"一方面|另一方面|不仅|而且|更是|另外|总之|换言之|由此可见|基于此"
)
_FIGURE_TABLE_RE = re.compile(r"(?:表|图|table|figure)\s*\d+(?:[-.]\d+)?", re.I)
_CITATION_MARK_RE = re.compile(r"(?:\[\d+(?:\s*[-,，]\s*\d+)*\]|［\d+］|[（(][^（）()]{0,28}(?:19|20)\d{2}[a-z]?[^（）()]{0,12}[）)]|doi\s*[:：]?\s*10\.\d{4,9}/\S+|https?://\S+)", re.I)
AIGC_ENGINE_VERSION = "aigc-heuristic-2.0"


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT_SPLIT_RE.split(text) if len(s.strip()) >= 6]


def _count_phrase_hits(text: str) -> tuple[int, list[str]]:
    hits = 0
    matched: list[str] = []
    for pattern, label, weight in _TEMPLATE_PATTERNS:
        found = re.findall(pattern, text)
        if found:
            hits += int(round(len(found) * weight))
            matched.append(label)
    return hits, matched


def _paragraph_analysis(p: str) -> dict:
    sentences = _sentences(p)
    if not sentences:
        return {"score": 0.0, "reasons": [], "suggestion": []}
    template_hits, template_labels = _count_phrase_hits(p)
    evidence = len(_EVIDENCE_RE.findall(p))
    first_person = len(_FIRST_PERSON_RE.findall(p))
    ai_phrases = len(_AI_PHRASE_RE.findall(p))
    connectors = len(_CONNECTOR_RE.findall(p))
    lengths = [len(re.sub(r"\s", "", s)) for s in sentences]
    avg_len = sum(lengths) / len(lengths)
    if len(lengths) >= 2:
        mean = avg_len
        std = math.sqrt(sum((x - mean) ** 2 for x in lengths) / len(lengths))
        cv = std / mean if mean else 1.0
        burstiness = (std - mean) / (std + mean) if (std + mean) else 0.0
    else:
        cv = 0.45
        burstiness = 0.0
    score = 15.0
    reasons: list[str] = []
    suggestions: list[str] = []
    if template_hits >= 2:
        score += min(34, template_hits * 4.2)
        reasons.append("模板化表达：" + "、".join(template_labels[:4]))
    if connectors >= 4:
        score += min(8, connectors * 1.2)
        reasons.append(f"连接/过渡词偏密（{connectors} 处），行文偏套路化")
    if ai_phrases >= 2:
        score += min(14, ai_phrases * 3.0)
        reasons.append(f"出现 {ai_phrases} 处工整对举/连接套式")
    if len(lengths) >= 4 and cv < 0.28:
        score += 12
        reasons.append("句长分布过于均匀，节奏缺少变化")
    if len(lengths) >= 4 and burstiness < -0.12:
        score += 4
        reasons.append("句长突发性偏低，长短句缺乏自然起伏")
    if avg_len > 42:
        score += 8
        reasons.append("平均句偏长且结构复杂")
    if evidence == 0:
        score += 10
        reasons.append("缺少具体数据、年份或引用支撑")
    else:
        score -= min(22, evidence * 5.5 + first_person * 2.0)
    if first_person:
        score -= min(8, first_person * 2.5)
    score = round(max(0.0, min(100.0, score)), 1)

    if template_labels:
        suggestions.append("把模板化连接词换成与上下文事实直接衔接的表述")
    if evidence == 0:
        suggestions.append("补充实验数据、样本量、时间范围或具体文献引用")
    if len(lengths) >= 4 and cv < 0.28:
        suggestions.append("调整长短句搭配，避免每句长度接近")
    if ai_phrases:
        suggestions.append("拆开过于工整的并列/对举句，用自然逻辑过渡")
    if connectors >= 4:
        suggestions.append("减少“首先/其次/此外/因此”等高频过渡词，让论证关系由事实本身衔接")
    if not suggestions:
        suggestions.append("可加入本研究的具体观察或限定条件，增强个性化论证")
    return {
        "score": score,
        "reasons": reasons[:5],
        "suggestions": suggestions[:4],
        "features": {
            "sentenceCount": len(sentences),
            "avgSentenceLength": round(avg_len, 1),
            "sentenceLengthCV": round(cv, 3),
            "burstiness": round(burstiness, 3),
            "connectorCount": connectors,
            "evidenceCount": evidence,
        },
    }


def _band(score: float) -> tuple[str, str]:
    if score < 35:
        return "low", "低疑似"
    if score < 65:
        return "medium", "中疑似"
    return "high", "高疑似"


def detect_heuristic(text: str) -> dict:
    norm = re.sub(r"\s", "", text)
    word_count = len(norm)
    if word_count == 0:
        raise ValueError("没有可分析的文本")
    paragraphs = [p.strip() for p in re.split(r"\n+", text) if len(p.strip()) >= 20]
    if not paragraphs:
        paragraphs = [text.strip()]
    sentences = _sentences(text)
    para_count = max(1, len(paragraphs))

    template_hits, template_labels = _count_phrase_hits(text)
    lexicon_hits = sum(text.count(w) for w in _AI_LEXICON)
    evidence_hits = len(_EVIDENCE_RE.findall(text))
    number_hits = len(_NUMBER_RE.findall(text))
    first_person_hits = len(_FIRST_PERSON_RE.findall(text))
    enumeration_hits = len(re.findall(r"(?:第[一二三四五六七八九十][，,、]?|（\d+）|\d+[\.、])\s*[^\n]{4,40}(?:[；;。])", text))
    dash_hits = len(re.findall(r"——", text))
    colon_list_hits = len(re.findall(r"[：:]\s*[^。\n]{2,20}[；;][^。\n]{2,20}", text))
    connector_hits = _CONNECTOR_RE.findall(text)
    connector_count = len(connector_hits)
    connector_density = connector_count / max(1, word_count) * 100.0
    figure_table_hits = len(_FIGURE_TABLE_RE.findall(text))
    citation_marker_hits = len(_CITATION_MARK_RE.findall(text))

    lengths = [len(re.sub(r"\s", "", s)) for s in sentences] or [0]
    avg_len = sum(lengths) / len(lengths)
    if len(lengths) >= 2:
        std = math.sqrt(sum((x - avg_len) ** 2 for x in lengths) / len(lengths))
        cv = std / avg_len if avg_len else 1.0
        burstiness = (std - avg_len) / (std + avg_len) if (std + avg_len) else 0.0
    else:
        cv = 0.5
        burstiness = 0.0
    long_sentence_ratio = (sum(1 for n in lengths if n > 55) / len(lengths)) if sentences else 0.0

    # 语义单调/重复度代理：连续字符二元组（bigram）去重比例；样本过短时置空避免误判
    zh_chars = "".join(ch for ch in norm if "\u4e00" <= ch <= "\u9fff")
    bigrams = [zh_chars[i:i + 2] for i in range(len(zh_chars) - 1)] if len(zh_chars) >= 60 else []
    lexical_diversity = (len(set(bigrams)) / len(bigrams)) if len(bigrams) >= 30 else None

    # 段落长度均匀度
    para_lengths = [len(re.sub(r"\s", "", p)) for p in paragraphs if len(re.sub(r"\s", "", p)) >= 20]
    paragraph_length_cv: float | None = None
    if len(para_lengths) >= 4:
        p_mean = sum(para_lengths) / len(para_lengths)
        p_std = math.sqrt(sum((x - p_mean) ** 2 for x in para_lengths) / len(para_lengths))
        paragraph_length_cv = p_std / p_mean if p_mean else 0.0

    # 段落开头重复度
    openings = [re.sub(r"\s", "", p)[:4] for p in paragraphs if len(re.sub(r"\s", "", p)) >= 8]
    opening_repeat = len(openings) - len(set(openings))
    opening_ratio = opening_repeat / max(1, len(openings))

    # 句长对称度
    symmetric = 0
    for i in range(len(lengths)):
        for j in range(i + 1, len(lengths)):
            if abs(lengths[i] - lengths[j]) <= max(2, 0.1 * max(lengths[i], lengths[j])):
                symmetric += 1
    pair_total = len(lengths) * (len(lengths) - 1) / 2 if len(lengths) >= 2 else 1
    symmetric_ratio = symmetric / max(1, pair_total)

    evidence_density_per_100 = evidence_hits / max(1, word_count) * 100
    paragraph_density = para_count / max(1, word_count / 1000)

    # 2.0 新增可解释特征：均做保守封顶，避免单一特征主导结果
    burstiness_score = min(4.0, max(0.0, (-0.08 - burstiness) * 16.0)) if len(sentences) >= 4 else 0.0
    lexical_score = min(4.0, max(0.0, (0.78 - lexical_diversity) * 20.0)) if lexical_diversity is not None else 0.0
    connector_score = min(6.0, connector_count * 0.9) if word_count >= 80 else min(3.0, connector_count * 0.6)
    paragraph_uniformity_score = (
        min(4.0, max(0.0, (0.30 - paragraph_length_cv) * 20.0)) if paragraph_length_cv is not None else 0.0
    )
    # 引用 / 图表 / DOI 等“可核验痕迹”作为降分证据（不代表内容质量本身）
    verifiable_relief = min(6.0, citation_marker_hits * 0.6 + figure_table_hits * 1.2)

    template_score = min(32.0, template_hits * 2.0)
    lexicon_score = min(12.0, lexicon_hits * 2.0)
    uniformity_score = max(0.0, min(15.0, (0.42 - cv) * 42.0)) if len(sentences) >= 4 else 0.0
    symmetry_score = min(9.0, symmetric_ratio * 11.0) if len(sentences) >= 4 else 0.0
    opening_score = min(8.0, opening_ratio * 14.0)
    enum_score = min(8.0, enumeration_hits * 2.5)
    pattern_score = min(6.0, (dash_hits + colon_list_hits) * 0.9)
    evidence_relief = min(
        24.0,
        evidence_density_per_100 * 3.0
        + min(8.0, first_person_hits * 1.6)
        + min(5.0, number_hits * 0.25),
    )

    raw = (
        12.0
        + template_score
        + lexicon_score
        + uniformity_score
        + burstiness_score
        + lexical_score
        + connector_score
        + paragraph_uniformity_score
        + symmetry_score
        + opening_score
        + enum_score
        + pattern_score
        - evidence_relief
        - verifiable_relief
    )
    if avg_len > 48:
        raw += 4
    if avg_len < 14:
        raw -= 4
    if word_count < 120:
        raw = min(raw, 55.0)  # 短文本样本不足，避免夸大高疑似
    score = round(max(0.0, min(100.0, raw)), 1)
    band, band_label = _band(score)

    signals = [
        {
            "key": "template",
            "label": "模板化连接/套式",
            "score": round(template_score, 1),
            "impact": "up",
            "description": f"命中 {template_hits} 处" + ("：" + "、".join(template_labels[:5]) if template_labels else ""),
        },
        {
            "key": "connector_density",
            "label": "过渡词/连接词密度",
            "score": round(connector_score, 1),
            "impact": "up",
            "description": f"命中 {connector_count} 处（每百字 {connector_density:.1f} 处）；过多会显得套路化",
        },
        {
            "key": "sentence_uniformity",
            "label": "句长均匀度",
            "score": round(uniformity_score, 1),
            "impact": "up",
            "description": f"平均句长 {avg_len:.1f} 字，变异系数 {cv:.2f}（越低越均匀）",
        },
        {
            "key": "burstiness",
            "label": "句长节奏（Burstiness）",
            "score": round(burstiness_score, 1),
            "impact": "up",
            "description": f"burstiness={burstiness:.2f}（越接近负值越机械；参考 GPTZero 等开源启发式）",
        },
        {
            "key": "lexical_diversity",
            "label": "词汇丰富度",
            "score": round(lexical_score, 1),
            "impact": "up" if lexical_score > 0 else "down",
            "description": (
                f"汉字 bigram 去重率 {lexical_diversity:.2f}（越高越丰富）"
                if lexical_diversity is not None
                else "文本过短，样本不足，本项不参与评分"
            ),
        },
        {
            "key": "paragraph_uniformity",
            "label": "段落长度均匀度",
            "score": round(paragraph_uniformity_score, 1),
            "impact": "up",
            "description": (
                f"段落长度变异系数 {paragraph_length_cv:.2f}（越低越像统一模板生成）"
                if paragraph_length_cv is not None
                else "段落数量不足，本项不参与评分"
            ),
        },
        {
            "key": "parallelism",
            "label": "对举/并列套式",
            "score": round(min(14.0, enum_score + symmetry_score + lexicon_score * 0.3), 1),
            "impact": "up",
            "description": f"工整并列套式命中 {max(enumeration_hits, len(_AI_PHRASE_RE.findall(text)))} 处，抽象词 {lexicon_hits} 个",
        },
        {
            "key": "evidence",
            "label": "具体证据密度",
            "score": round(evidence_relief + verifiable_relief, 1),
            "impact": "down",
            "description": (
                f"数据/年份/引用命中 {evidence_hits} 处，第一人称研究表述 {first_person_hits} 处，"
                f"图表引用 {figure_table_hits} 处，参考文献/DOI/URL 标注 {citation_marker_hits} 处（越多越降分）"
            ),
        },
        {
            "key": "opening_variety",
            "label": "段落开头多样性",
            "score": round(opening_score, 1),
            "impact": "up",
            "description": f"段落开头重复度 {opening_ratio * 100:.0f}%",
        },
    ]

    # 高风险段落（仅输出有限长度摘录，避免保存全文）
    paragraph_results: list[dict] = []
    offset = 0
    for p in re.split(r"(\n+)", text):
        if not p.strip() or re.fullmatch(r"\n+", p):
            offset += len(p)
            continue
        start = offset
        offset += len(p)
        cleaned = p.strip()
        if len(re.sub(r"\s", "", cleaned)) < 35 or re.match(r"^(\[\d+\]|参考文献|关键词|Key\s*words|摘\s*要|Abstract)", cleaned, re.I):
            continue
        pa = _paragraph_analysis(cleaned)
        if pa["score"] >= 42:
            excerpt = cleaned[:90] + ("…" if len(cleaned) > 90 else "")
            paragraph_results.append(
                {
                    "offset": start,
                    "length": len(cleaned),
                    "score": pa["score"],
                    "risk": _band(pa["score"])[1],
                    "excerpt": excerpt,
                    "reasons": pa["reasons"],
                    "suggestions": pa["suggestions"],
                }
            )
    paragraph_results.sort(key=lambda x: x["score"], reverse=True)
    high_paragraphs = paragraph_results[:5]

    suggestions = []
    if template_score >= 8 or connector_score >= 4:
        suggestions.append("减少“首先/其次/最后、综上所述、由此可见、此外/因此”等模板化连接词，改用事实与论证关系自然衔接。")
    if uniformity_score >= 6 or burstiness_score >= 2.5:
        suggestions.append("调整句长节奏，穿插短句与长句，避免连续使用结构相近的长句。")
    if evidence_relief + verifiable_relief < 8:
        suggestions.append("补充本研究的具体实验条件、数据、样本量、图表编号或文献引用，让论证更有据可查。")
    if any(s.get("impact") == "up" and s["score"] >= 5 for s in signals[6:7]):
        suggestions.append("把“一方面……另一方面”“不仅……更是”等工整对举改为直接陈述。")
    if lexical_score >= 2.0:
        suggestions.append("替换重复出现的抽象词与套话，用更具体的对象、动作和结果组织句子。")
    if paragraph_uniformity_score >= 2.0:
        suggestions.append("按论证需要调整段落长短，避免每段字数与结构过于接近。")
    if not suggestions:
        suggestions.append("整体表达较自然，可继续核对论证细节和引用规范。")

    if score >= 65:
        summary = "文本中存在较密集的模板化表达或句长高度均匀等特征，建议逐段复核并补充具体研究细节。"
    elif score >= 35:
        summary = "文本存在一定模板化或均匀化特征，建议结合具体数据与个性化表述进行润色。"
    else:
        summary = "未发现明显的模板化聚集特征；该结果仅为风格启发式参考。"

    return {
        "provider": "local_heuristic",
        "providerLabel": "本地可解释启发式预检",
        "engineVersion": AIGC_ENGINE_VERSION,
        "score": score,
        "band": band,
        "bandLabel": band_label,
        "summary": summary,
        "signals": signals,
        "highRiskParagraphs": high_paragraphs,
        "highRiskParagraphCount": len(paragraph_results),
        "metrics": {
            "engineVersion": AIGC_ENGINE_VERSION,
            "wordCount": word_count,
            "paragraphCount": para_count,
            "sentenceCount": len(sentences),
            "avgSentenceLength": round(avg_len, 1),
            "sentenceLengthCV": round(cv, 3),
            "burstiness": round(burstiness, 3),
            "longSentenceRatio": round(long_sentence_ratio, 3),
            "lexicalDiversity": round(lexical_diversity, 3) if lexical_diversity is not None else None,
            "paragraphLengthCV": round(paragraph_length_cv, 3) if paragraph_length_cv is not None else None,
            "connectorCount": connector_count,
            "connectorDensityPer100": round(connector_density, 2),
            "figureTableRefs": figure_table_hits,
            "citationMarkers": citation_marker_hits,
            "templateHits": template_hits,
            "evidenceHits": evidence_hits,
            "templateLabels": template_labels[:8],
            "suggestedActionCount": len(high_paragraphs),
        },
        "suggestions": suggestions,
        "disclaimers": [
            "AI 疑似率由本地可解释文本特征估算，仅作为提交前自查参考，不等同于任何第三方 AIGC 检测结论。",
            "我们不会承诺“保证通过检测”或“保证降低 AI 率”，请对论文内容与引用真实性负责。",
        ],
    }


class ExternalAIGCError(RuntimeError):
    pass


class ExternalAIGCProvider:
    """可配置的外部 AIGC 检测适配器（如朱雀/GPTZero 等）。

    不同服务 JSON 字段存在差异，本适配器兼容常见字段：
    score / ai_score / aiScore / probability / data.score / result.score。
    未配置 URL 时不会启用。请求失败时由上层回退本地启发式。
    """

    def __init__(
        self,
        endpoint: str,
        api_key: str = "",
        *,
        timeout: float = 12.0,
        transport: httpx.BaseTransport | None = None,
        provider_name: str = "external_aigc",
    ):
        self.endpoint = endpoint.strip()
        self.api_key = api_key.strip()
        self.timeout = timeout
        self.provider_name = provider_name
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def detect(self, text: str) -> dict:
        if not self.endpoint:
            raise ExternalAIGCError("未配置外部 AIGC 检测地址")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
            headers["X-API-Key"] = self.api_key
        try:
            resp = self._client.post(self.endpoint, json={"text": text}, headers=headers)
        except httpx.TimeoutException as exc:
            raise ExternalAIGCError("外部 AIGC 服务连接超时") from exc
        except httpx.HTTPError as exc:
            raise ExternalAIGCError("外部 AIGC 服务网络异常") from exc
        if resp.status_code >= 400:
            raise ExternalAIGCError(f"外部 AIGC 服务返回 HTTP {resp.status_code}")
        try:
            payload = resp.json()
        except ValueError as exc:
            raise ExternalAIGCError("外部 AIGC 服务返回格式异常") from exc
        score = _extract_score(payload)
        if score is None:
            raise ExternalAIGCError("外部 AIGC 服务返回中未找到可识别的疑似率字段")
        band, band_label = _band(score)
        return {
            "provider": self.provider_name,
            "providerLabel": "外部 AIGC 检测服务（参考）",
            "score": score,
            "band": band,
            "bandLabel": band_label,
            "summary": "外部 AIGC 检测结果仅供参考，不构成官方结论。",
            "signals": [],
            "highRiskParagraphs": [],
            "highRiskParagraphCount": 0,
            "metrics": {"wordCount": len(re.sub(r"\s", "", text))},
            "suggestions": ["根据具体段落补充研究细节与引用，勿以规避检测替代真实写作。"],
            "external": True,
            "disclaimers": [
                "外部检测服务结果受其模型与政策影响，仅供参考，不代表任何官方结论。",
                "论文提交至该服务时，其数据处理规则以该服务官方政策为准。",
            ],
        }


def _extract_score(payload: Any) -> float | None:
    if not isinstance(payload, dict):
        return None
    candidates: list[Any] = []
    for key in ("score", "ai_score", "aiScore", "probability", "ai_probability", "result", "data"):
        if key in payload:
            val = payload[key]
            if isinstance(val, dict):
                for sub in ("score", "ai_score", "aiScore", "probability", "ai_probability"):
                    if sub in val:
                        candidates.append(val[sub])
            elif isinstance(val, (int, float)):
                candidates.append(val)
    # 若 result/label 是字符串（如 "high"）则无法换算，返回 None
    for val in candidates:
        try:
            num = float(val)
        except (TypeError, ValueError):
            continue
        if 0 <= num <= 1:
            num *= 100
        if 0 <= num <= 100:
            return round(num, 1)
    return None


def run_aigc(text: str, external: ExternalAIGCProvider | None = None) -> dict:
    """优先外部服务；外部服务失败或未配置时回退本地启发式，并显式标注。"""
    if external is not None:
        try:
            result = external.detect(text)
            result.setdefault("fallback", False)
            return result
        except Exception as exc:  # 对外只暴露脱敏原因
            local = detect_heuristic(text)
            local["provider"] = "local_heuristic_fallback"
            local["providerLabel"] = "本地可解释启发式预检（外部服务不可用，已回退）"
            local["fallback"] = True
            local["externalError"] = str(exc) if isinstance(exc, ExternalAIGCError) else "外部 AIGC 服务暂不可用"
            return local
    result = detect_heuristic(text)
    result.setdefault("fallback", False)
    return result


def build_external_from_env() -> ExternalAIGCProvider | None:
    url = os.getenv("PAPERFORGE_AIGC_API_URL", "").strip()
    key = os.getenv("PAPERFORGE_AIGC_API_KEY", "").strip()
    if not url:
        return None
    name = os.getenv("PAPERFORGE_AIGC_PROVIDER_NAME", "external_aigc").strip() or "external_aigc"
    return ExternalAIGCProvider(url, key, provider_name=name)