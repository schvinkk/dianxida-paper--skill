"""辅助改写（语言润色）引擎。

定位：只改表达，不改事实、引用、数字与专有名词；输出可审阅的改写建议。
红线：不宣传“AI 代写”，不承诺“保证通过查重/降低 AI 率”，用户对最终文本负责。
"""
from __future__ import annotations

import io
import os
import re
from collections import Counter

import httpx
from docx import Document

from .aigc import detect_heuristic

MODES = ("light", "balanced", "deep")

# 仅在语义基本不变的前提下替换高频模板化表达
_PHRASE_RULES: list[tuple[str, list[str], str]] = [
    ("综上所述", ["总体来看", "综合来看"], "弱化模板化总结词"),
    ("由此可见", ["据此可以判断", "从这个角度看"], "弱化模板化推断词"),
    ("值得注意的是", ["需要关注的是", "还应看到"], "弱化模板化提示词"),
    ("总而言之", ["总体而言", "概括来看"], "弱化模板化总结词"),
    ("显著提升", ["明显提高", "有较明显提升"], "表达更平实"),
    ("显著提高", ["明显提高", "有较明显提高"], "表达更平实"),
    ("显著改善", ["明显改善", "有所改善"], "表达更平实"),
    ("具有重要的现实意义", ["对现实实践有参考价值"], "减少空泛拔高"),
    ("具有重要的理论意义", ["对相关理论研究有参考价值"], "减少空泛拔高"),
    ("进行实验", ["开展实验"], "动词搭配更自然"),
    ("进行分析", ["开展分析"], "动词搭配更自然"),
    ("进行研究", ["开展研究"], "动词搭配更自然"),
    ("进行对比", ["开展对比"], "动词搭配更自然"),
    ("进行讨论", ["展开讨论"], "动词搭配更自然"),
    ("在当今社会", ["在当前背景下"], "减少宏大铺垫"),
    ("随着时代的变迁", ["随着外部条件变化"], "减少套话"),
    ("至关重要", ["十分关键", "很关键"], "表达更平实"),
    ("不可忽视", ["不容忽略", "需要重视"], "表达更平实"),
]

# 保护：引号内容、引用标注、数字带单位、网址/邮箱、英文词、数学公式、占位符
_PROTECT_RE = re.compile(
    r"“[^”]{1,200}”|「[^」]{1,200}」|『[^』]{1,200}』|\"[^\"]{1,200}\"|"
    r"\[\d+(?:\s*[-–,，]\s*\d+)*\]|［\d+(?:\s*[-–,，]\s*\d+)*］|"
    r"[（(][^（）()]{0,36}(?:19|20)\d{2}[a-z]?[^（）()]{0,18}[）)]|"
    r"\$[^$]{1,120}\$|"
    r"(?:https?://|www\.)[^\s，。；]+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+|"
    r"\d+(?:\.\d+)?(?:\s*%|％|\s*(?:mg|kg|mL|ml|L|cm|mm|km|m|s|min|h|Pa|kPa|MPa|Hz|℃|mmol|μmol|mg/kg))?|"
    r"[A-Za-z][A-Za-z0-9._\-]{1,}"
)

_SENTENCE_RE = re.compile(r"[^。！？!?；;\n]+[。！？!?；;]?")
_ENUM_TRANSFORM = [
    (re.compile(r"首先[，,]\s*([^；;。]{4,80})[；;]\s*其次[，,]\s*([^；;。]{4,80})[；;]\s*(?:再次|最后)[，,]\s*([^；;。]{4,120})。"),
     r"先\1；进而\2；最终\3。"),
]


class RewriteError(ValueError):
    pass


def _protect(text: str) -> tuple[str, list[str]]:
    tokens: list[str] = []

    def repl(m: re.Match) -> str:
        tokens.append(m.group(0))
        return f"\ue000{len(tokens) - 1}\ue001"

    return _PROTECT_RE.sub(repl, text), tokens


def _restore(text: str, tokens: list[str]) -> str:
    def repl(m: re.Match) -> str:
        idx = int(m.group(1))
        return tokens[idx] if 0 <= idx < len(tokens) else m.group(0)

    return re.sub(r"\ue000(\d+)\ue001", repl, text)


def _pick(variants: list[str], seed: int) -> str:
    return variants[seed % len(variants)]


def _display(text: str) -> str:
    return re.sub(r"\ue000(\d+)\ue001", "〔受保护片段〕", text)


def _rewrite_sentence(sentence: str, mode: str, counter: list[int], changes: list[dict]) -> str:
    """对已保护占位符的单句进行轻量改写。"""
    out = sentence
    max_phrase_changes = {"light": 1, "balanced": 2, "deep": 4}[mode]
    phrase_changes = 0

    for original, variants, reason in _PHRASE_RULES:
        if out.count(original) and phrase_changes < max_phrase_changes:
            replacement = _pick(variants, counter[0])
            counter[0] += 1
            new_out = out.replace(original, replacement)
            if new_out != out:
                changes.append(
                    {
                        "type": "phrase",
                        "original": original,
                        "replacement": replacement,
                        "reason": reason,
                    }
                )
                out = new_out
                phrase_changes += 1

    if mode in ("balanced", "deep"):
        # 长句拆分：仅在“，同时/并且/此外/另外”后接完整分句时改为分号
        if len(out) >= 46:
            new_out = re.sub(r"，(?:同时|并且|此外|另外)，\s*(?=[\u4e00-\u9fff])", "；", out, count=1)
            if new_out != out:
                changes.append(
                    {
                        "type": "sentence_split",
                        "original": _display(out)[:100],
                        "replacement": _display(new_out)[:100],
                        "reason": "长句拆分，降低句式均匀度",
                    }
                )
                out = new_out

        # A 对 B 产生影响 -> B 受到 A 的影响（仅匹配纯中文短语，保留占位符区域不触碰）
        if len(out) >= 18:
            m = re.match(
                r"^([\u4e00-\u9fff]{2,12})对([\u4e00-\u9fff]{2,16})(?:产生|造成|带来)(?:了)?([\u4e00-\u9fff]{1,4}?)(影响|作用|效果)$",
                out.rstrip("。！？!?；;"),
            )
            if m:
                end_punct = out[len(out.rstrip("。！？!?；;")):]
                new_out = f"{m.group(2)}受到{m.group(1)}的{m.group(4)}{m.group(5)}{end_punct}"
                if new_out != out:
                    changes.append(
                        {
                            "type": "voice",
                            "original": _display(out)[:100],
                            "replacement": _display(new_out)[:100],
                            "reason": "主被动语态转换",
                        }
                    )
                    out = new_out

    return out


def _rewrite_paragraph(paragraph: str, mode: str, counter: list[int], changes: list[dict]) -> str:
    stripped = paragraph.strip()
    if not stripped:
        return paragraph
    pre = paragraph
    if mode == "deep":
        for pattern, replacement in _ENUM_TRANSFORM:
            if pattern.search(pre):
                new_pre = pattern.sub(replacement, pre)
                if new_pre != pre:
                    changes.append(
                        {
                            "type": "structure",
                            "original": "首先/其次/最后 模板列举",
                            "replacement": "先/进而/最终 自然衔接",
                            "reason": "打散工整的三段式模板结构",
                        }
                    )
                    pre = new_pre
                    break
    protected, tokens = _protect(pre)
    sentences = _SENTENCE_RE.findall(protected)
    if not sentences:
        return paragraph
    rewritten_parts = [_rewrite_sentence(s, mode, counter, changes) for s in sentences]
    rewritten = "".join(rewritten_parts)
    return _restore(rewritten, tokens)


def rewrite_text_local(text: str, mode: str = "balanced") -> dict:
    if mode not in MODES:
        raise RewriteError(f"不支持的改写模式：{mode}")
    counter = [0]
    changes: list[dict] = []
    paragraphs = re.split(r"(\n+)", text)
    output_parts: list[str] = []
    changed_paragraphs = 0
    for idx, part in enumerate(paragraphs):
        if not part or part.isspace():
            output_parts.append(part)
            continue
        before_count = len(changes)
        new_part = _rewrite_paragraph(part, mode, counter, changes)
        if new_part != part:
            changed_paragraphs += 1
        output_parts.append(new_part)
    rewritten = "".join(output_parts)

    # 保护令牌完整性二次校验：改写前后所有受保护片段必须全部原样保留
    before_tokens = Counter(_PROTECT_RE.findall(text))
    after_tokens = Counter(_PROTECT_RE.findall(rewritten))
    if before_tokens != after_tokens:
        # 理论上不会触发；一旦触发则回退原文，避免破坏引用/数字
        rewritten = text
        changes = []
        changed_paragraphs = 0

    before_score = detect_heuristic(text).get("score", 0.0) if text.strip() else 0.0
    after_score = detect_heuristic(rewritten).get("score", 0.0) if rewritten.strip() else 0.0
    return {
        "rewrittenText": rewritten,
        "mode": mode,
        "engine": "local_rule",
        "engineLabel": "本地规则改写",
        "changed": rewritten != text,
        "changedParagraphs": changed_paragraphs,
        "changesCount": len(changes),
        "changes": changes[:80],
        "stats": {
            "charsBefore": len(text),
            "charsAfter": len(rewritten),
            "paragraphsBefore": len([p for p in re.split(r"\n+", text) if p.strip()]),
            "paragraphsAfter": len([p for p in re.split(r"\n+", rewritten) if p.strip()]),
        },
        "heuristics": {
            "aigcBefore": before_score,
            "aigcAfter": after_score,
            "note": "启发式分数变化不代表任何第三方检测结论",
        },
        "disclaimers": [
            "改写结果仅为辅助表达建议，请逐句核对事实、术语、引用与数字是否被正确保留。",
            "不承诺“保证通过查重”或“保证降低 AI 率”，最终文本由用户负责。",
        ],
    }


class LLMRewriter:
    """OpenAI 兼容 Chat Completions 改写器（可选；失败自动回退本地规则）。"""

    def __init__(
        self,
        api_base: str,
        api_key: str,
        model: str,
        *,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ):
        self.api_base = api_base.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def rewrite(self, text: str, mode: str) -> str:
        system = (
            "你是学术论文语言润色助手。只改表达，不改事实、观点、引用、数字、公式、专有名词。"
            "保留所有引号内容与引用标注原样。不承诺或声称降低查重率/AI率。"
            "请直接返回改写后的完整文本，不要添加解释。"
        )
        user = f"改写模式：{mode}\n请润色以下文本：\n{text}"
        try:
            resp = self._client.post(
                f"{self.api_base}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json={
                    "model": self.model,
                    "temperature": 0.25,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                },
            )
        except httpx.HTTPError as exc:
            raise RewriteError("LLM 服务网络异常") from exc
        if resp.status_code >= 400:
            raise RewriteError(f"LLM 服务返回 HTTP {resp.status_code}")
        try:
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise RewriteError("LLM 服务返回格式异常") from exc
        if not isinstance(content, str) or not content.strip():
            raise RewriteError("LLM 未返回有效改写文本")
        return content.strip()


def rewrite_text(
    text: str,
    mode: str = "balanced",
    *,
    llm: LLMRewriter | None = None,
) -> dict:
    if not text or not text.strip():
        raise RewriteError("请提供需要改写的文本")
    if len(text) > 60_000:
        raise RewriteError("单次在线改写文本过长（上限 60000 字符），请分段处理")
    if llm is not None and len(text) <= 12_000:
        try:
            llm_text = llm.rewrite(text, mode)
            # 校验保护片段完整性，避免模型丢失引用/数字
            if Counter(_PROTECT_RE.findall(text)) != Counter(_PROTECT_RE.findall(llm_text)):
                raise RewriteError("LLM 改写丢失了引用/数字/专有名词，已回退本地规则")
            local = rewrite_text_local(text, mode)
            before_score = detect_heuristic(text).get("score", 0.0)
            after_score = detect_heuristic(llm_text).get("score", 0.0)
            return {
                "rewrittenText": llm_text,
                "mode": mode,
                "engine": "llm",
                "engineLabel": "大模型辅助润色",
                "changed": llm_text != text,
                "changedParagraphs": len([p for p in re.split(r"\n+", text) if p.strip()]),
                "changesCount": 0,
                "changes": [],
                "stats": {
                    "charsBefore": len(text),
                    "charsAfter": len(llm_text),
                    "paragraphsBefore": len([p for p in re.split(r"\n+", text) if p.strip()]),
                    "paragraphsAfter": len([p for p in re.split(r"\n+", llm_text) if p.strip()]),
                },
                "heuristics": {
                    "aigcBefore": before_score,
                    "aigcAfter": after_score,
                    "note": "启发式分数变化不代表任何第三方检测结论",
                },
                "disclaimers": local["disclaimers"],
            }
        except RewriteError as exc:
            local = rewrite_text_local(text, mode)
            local["warning"] = f"LLM 不可用，已回退本地规则：{exc}"
            local["fallback"] = True
            return local
    return rewrite_text_local(text, mode)


def build_llm_from_env() -> LLMRewriter | None:
    base = os.getenv("PAPERFORGE_LLM_API_BASE", "").strip()
    key = os.getenv("PAPERFORGE_LLM_API_KEY", "").strip()
    model = os.getenv("PAPERFORGE_LLM_MODEL", "").strip()
    if not (base and key and model):
        return None
    return LLMRewriter(base, key, model)


def _is_rewritable_paragraph(p) -> bool:
    text = p.text.strip()
    if len(text) < 24:
        return False
    style_name = (p.style.name if p.style is not None else "") or ""
    if re.search(r"(heading|标题|title|caption|题注|toc|目录)", style_name, re.I):
        return False
    if re.match(r"^(摘\s*要|abstract|目\s*录|关键词|key\s*words|参考文献|致\s*谢|附\s*录|\[\d+\])", text, re.I):
        return False
    if re.match(r"^(图|表)\s*\d+", text):
        return False
    xml = p._p.xml
    if any(tag in xml for tag in ("<w:drawing", "<w:pict", "<m:oMath", "<w:object", "<w:hyperlink", "<w:fldChar")):
        return False
    return True


def rewrite_docx(
    data: bytes,
    mode: str = "balanced",
    *,
    llm: LLMRewriter | None = None,
) -> tuple[bytes, dict]:
    """按段落改写 DOCX 正文，尽量保留原段落属性与首个 run 的字体格式。

    - 跳过标题、图表题注、目录、参考文献条目、含图片/公式/超链接/域的段落；
    - 不改动表格结构与内容、图片、公式、页眉页脚；
    - 输出在内存中生成，不落盘。
    """
    if mode not in MODES:
        raise RewriteError(f"不支持的改写模式：{mode}")
    if len(data) > 30 * 1024 * 1024:
        raise RewriteError("文件过大，当前上限 30 MB")
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise RewriteError("无法打开 Word 文档，请确认是有效的 .docx 文件") from exc

    total_text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    paragraphs_changed = 0
    changes_count = 0
    notes: list[str] = []
    for p in doc.paragraphs:
        if not _is_rewritable_paragraph(p):
            continue
        original = p.text
        result = rewrite_text(original, mode, llm=llm)
        new_text = result.get("rewrittenText", original)
        if not new_text or new_text == original:
            continue
        # 保留段落属性与首个 run 的 rPr；替换全部 run 文本
        runs = p.runs
        if not runs:
            p.add_run(new_text)
        else:
            first = runs[0]
            first.text = new_text
            for r in runs[1:]:
                r._element.getparent().remove(r._element)
        # 清除残余超链接等可能重复文本（本函数已跳过超链接段落）
        paragraphs_changed += 1
        changes_count += int(result.get("changesCount", 1) or 1)

    if paragraphs_changed == 0:
        notes.append("未发现满足条件的正文段落（仅改写普通正文段落，跳过标题/参考文献/图表/公式）。")

    out = io.BytesIO()
    doc.save(out)
    out_bytes = out.getvalue()

    before_score = detect_heuristic(total_text).get("score", 0.0) if total_text.strip() else 0.0
    # 仅对改写前后段落全文做近似分数展示
    rewritten_preview = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    after_score = detect_heuristic(rewritten_preview).get("score", 0.0) if rewritten_preview.strip() else 0.0
    report = {
        "mode": mode,
        "changed": paragraphs_changed > 0,
        "changedParagraphs": paragraphs_changed,
        "changesCount": changes_count,
        "notes": notes,
        "stats": {
            "paragraphs": len([p for p in doc.paragraphs if p.text.strip()]),
            "charsAfter": len(rewritten_preview),
        },
        "heuristics": {
            "aigcBefore": before_score,
            "aigcAfter": after_score,
            "note": "启发式分数变化不代表任何第三方检测结论",
        },
        "disclaimers": [
            "改写结果仅为辅助表达建议，请逐句核对事实、术语、引用与数字。",
            "图片、表格、公式与页眉页脚保持不变；不承诺通过任何检测。",
        ],
    }
    return out_bytes, report