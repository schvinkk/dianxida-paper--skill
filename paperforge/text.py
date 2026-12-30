"""安全的内存文档解析、字数统计与文本规范化工具。

隐私约定：
- 所有解析仅在内存中完成，本模块不写入任何文件。
- 异常信息不得包含论文正文或完整文件名。
"""
from __future__ import annotations

import io
import os
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from typing import Iterable

from docx import Document
from lxml import etree
from pypdf import PdfReader

ALLOWED_EXTENSIONS = (".docx", ".pdf", ".txt", ".md")
DEFAULT_MAX_BYTES = 30 * 1024 * 1024
MAX_DOCX_XML_BYTES = 80 * 1024 * 1024
MAX_DOCX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
MAX_DOCX_ENTRIES = 512
MAX_ZIP_COMPRESSION_RATIO = 120
MAX_PDF_PAGES = 500
MAX_TEXT_CHARS = 2_000_000

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W = f"{{{W_NS}}}"
M = f"{{{M_NS}}}"

_CHINESE_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_WORD_TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:[._\-'][A-Za-z0-9]+)*")
_CITATION_RE = re.compile(
    r"(\[\d+(?:\s*[-–,，]\s*\d+)*\]|［\d+(?:\s*[-–,，]\s*\d+)*］|"
    r"[（(][^（）()]{0,36}(?:19|20)\d{2}[a-z]?[^（）()]{0,18}[）)]|"
    r"\[\d{1,3}\])"
)
_QUOTE_RE = re.compile(r"[“\"『「][^”\"』」]{4,}[”\"』」]")


class DocumentParseError(ValueError):
    """面向用户的文档解析错误（消息可直接展示，不含正文）。"""


@dataclass
class ParsedDocument:
    text: str
    paragraphs: list[str]
    char_count: int
    char_count_no_space: int
    word_count: int
    chinese_chars: int
    latin_tokens: int
    source_format: str
    page_count: int | None = None
    title_hint: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def billable_units(self) -> int:
        return self.word_count


@dataclass
class NormalizedText:
    """保留原文到规范化文本的位置映射，用于精确高亮。"""

    original: str
    norm: str
    index_map: list[int]

    def orig_span(self, start: int, end: int) -> tuple[int, int]:
        if not self.index_map or start >= len(self.index_map):
            return (0, 0)
        start = max(0, start)
        end = min(len(self.index_map), end)
        if end <= start:
            return (0, 0)
        return self.index_map[start], self.index_map[end - 1] + 1


def _normalize_line_endings(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = re.sub(r"[ \t\u00a0]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_paragraphs(text: str) -> list[str]:
    parts = [re.sub(r"[ \t\u3000]+", " ", p).strip() for p in re.split(r"\n+", text)]
    return [p for p in parts if p]


def count_words(text: str) -> tuple[int, int, int]:
    """返回 (中文/英文/数字混合字数, 汉字数, 英文数字词数)。

    字数口径对齐 Word「字数」：每个汉字计 1，每个英文/数字词计 1。
    金额估算以此字数为准，页面会同时展示“字符数（不含空格）”方便核对。
    """
    chinese = len(_CHINESE_RE.findall(text))
    latin = len(_WORD_TOKEN_RE.findall(text))
    return chinese + latin, chinese, latin


def mask_filename(filename: str | None) -> str:
    """脱敏文件名：保留少量前缀和扩展名，不把完整文件名写入日志/数据库。"""
    original = (filename or "").strip()
    raw = os.path.basename(original.replace("\\", "/")).strip()
    if not raw:
        return "document"
    stem, ext = os.path.splitext(raw)
    ext = ext.lower() if ext.lower() in ALLOWED_EXTENSIONS else ""
    stem = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff_-]", "", stem)
    if not stem:
        return f"document{ext}"
    keep = stem[:2] if len(stem) > 2 else stem[:1]
    return f"{keep}***{ext}"


def _collect_paragraph_text(p: etree._Element) -> str:
    chunks: list[str] = []

    def walk(el: etree._Element) -> None:
        tag = el.tag
        if tag == f"{W}delText" or tag == f"{W}instrText":
            return
        if tag in (f"{W}t", f"{M}t"):
            chunks.append(el.text or "")
        elif tag == f"{W}tab":
            chunks.append("\t")
        elif tag in (f"{W}br", f"{W}cr"):
            chunks.append("\n")
        for child in el:
            walk(child)

    walk(p)
    return "".join(chunks)


def _extract_docx_paragraphs(data: bytes) -> tuple[str, list[str]]:
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise DocumentParseError("文件不是有效的 Word (.docx) 文档")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_DOCX_ENTRIES:
            raise DocumentParseError("Word 文档内部结构异常（文件条目过多），已拒绝处理")
        names = {info.filename for info in infos}
        if "word/document.xml" not in names or "[Content_Types].xml" not in names:
            raise DocumentParseError("Word 文档缺少正文结构，无法解析")
        total_uncompressed = sum(max(0, info.file_size) for info in infos)
        if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
            raise DocumentParseError("Word 文档解压后体积过大，已拒绝处理")
        for info in infos:
            if info.compress_size > 0 and info.file_size > 8 * 1024 * 1024:
                if info.file_size / info.compress_size > MAX_ZIP_COMPRESSION_RATIO:
                    raise DocumentParseError("Word 文档压缩比异常（疑似压缩炸弹），已拒绝处理")
        total_xml = sum(
            info.file_size for info in infos if info.filename.startswith("word/") and info.filename.endswith(".xml")
        )
        if total_xml > MAX_DOCX_XML_BYTES:
            raise DocumentParseError("Word 文档解压后体积过大，已拒绝处理")
        try:
            parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, recover=False, load_dtd=False)
            root = etree.fromstring(zf.read("word/document.xml"), parser=parser)
        except etree.XMLSyntaxError as exc:
            raise DocumentParseError("Word 文档 XML 结构损坏，无法解析") from exc
    body = root.find(f"{W}body")
    if body is None:
        raise DocumentParseError("Word 文档缺少正文，无法解析")

    paragraphs: list[str] = []

    def handle_block(el: etree._Element) -> None:
        tag = el.tag
        if tag == f"{W}p":
            txt = _collect_paragraph_text(el)
            cleaned = re.sub(r"[ \t\u3000]+", " ", txt).strip()
            if cleaned:
                paragraphs.append(cleaned)
        elif tag == f"{W}tbl":
            for tr in el.findall(f"{W}tr"):
                for tc in tr.findall(f"{W}tc"):
                    for child in tc:
                        handle_block(child)
        elif tag == f"{W}sdt":
            content = el.find(f"{W}sdtContent")
            if content is not None:
                for child in content:
                    handle_block(child)

    for child in body:
        handle_block(child)
    if not paragraphs:
        raise DocumentParseError("Word 文档中没有可提取的文本内容")
    return _normalize_line_endings("\n".join(paragraphs)), paragraphs


def _extract_pdf_text(data: bytes) -> tuple[str, int]:
    if not data.lstrip()[:5].startswith(b"%PDF"):
        raise DocumentParseError("文件不是有效的 PDF 文档")
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
    except Exception as exc:  # pypdf 的异常类型较多，统一转成用户可读错误
        raise DocumentParseError("PDF 文件损坏或无法打开") from exc
    if reader.is_encrypted:
        try:
            decrypted = reader.decrypt("")
        except Exception:
            decrypted = 0
        if not decrypted:
            raise DocumentParseError("PDF 已加密，请移除密码后重新上传")
    pages = len(reader.pages)
    if pages > MAX_PDF_PAGES:
        raise DocumentParseError(f"PDF 页数过多（{pages} 页，最多支持 {MAX_PDF_PAGES} 页）")
    chunks: list[str] = []
    for page in reader.pages:
        try:
            chunks.append(page.extract_text() or "")
        except Exception:
            chunks.append("")
    text = _normalize_line_endings("\n".join(chunks))
    if len(re.sub(r"\s", "", text)) < 20:
        raise DocumentParseError("未能从 PDF 提取到有效文本，可能是扫描件；请先 OCR 或上传 Word 版")
    return text, pages


def _decode_text(data: bytes) -> str:
    # UTF-16 BOM 是合法文本文件，先按 BOM 解码，避免被 NUL 字节误判为二进制
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise DocumentParseError("文本文件编码无法识别，请使用 UTF-8 或 GB18030 编码") from exc
    sample = data[:8192]
    if b"\x00" in sample or sample.count(b"\x00") > 0:
        raise DocumentParseError("文本文件包含二进制内容，请上传 UTF-8 / GB18030 编码的纯文本")
    for enc in ("utf-8-sig", "utf-8", "gb18030", "big5"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise DocumentParseError("文本文件编码无法识别，请使用 UTF-8 或 GB18030 编码")


def extract_title_hint(paragraphs: Iterable[str]) -> str:
    for p in paragraphs:
        t = p.strip()
        if 4 <= len(t) <= 80 and not re.search(r"^(摘\s*要|abstract|目\s*录|关键词|key\s*words)", t, re.I):
            if not re.search(r"(大学|学院|毕业论文|本科|学位论文)", t) or len(t) > 12:
                return t
    return ""


def parse_document(
    data: bytes,
    filename: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    allow_extensions: tuple[str, ...] = ALLOWED_EXTENSIONS,
) -> ParsedDocument:
    """在内存中解析上传文件；绝不落盘。支持 .docx / .pdf / .txt / .md。"""
    if not data:
        raise DocumentParseError("上传文件为空")
    if len(data) > max_bytes:
        raise DocumentParseError(f"文件过大，当前上限 {max_bytes // (1024 * 1024)} MB")
    ext = os.path.splitext(filename or "")[1].lower()
    if not ext:
        raise DocumentParseError("无法识别文件类型，请上传 Word (.docx)、PDF、TXT 或 Markdown")
    if ext == ".doc":
        raise DocumentParseError("暂不支持旧版 .doc，请先另存为 .docx 后上传")
    if ext not in allow_extensions:
        raise DocumentParseError(f"不支持的文件类型 {ext}，仅支持 Word (.docx)、PDF、TXT、Markdown")

    pages: int | None = None
    warnings: list[str] = []
    if ext == ".docx":
        text, paragraphs = _extract_docx_paragraphs(data)
        source_format = "docx"
    elif ext == ".pdf":
        text, pages = _extract_pdf_text(data)
        paragraphs = split_paragraphs(text)
        source_format = "pdf"
    else:
        text = _normalize_line_endings(_decode_text(data))
        paragraphs = split_paragraphs(text)
        source_format = "markdown" if ext == ".md" else "txt"

    if len(text) > MAX_TEXT_CHARS:
        raise DocumentParseError(f"文档字数超过系统上限（约 {MAX_TEXT_CHARS // 10000} 万字）")
    if not re.sub(r"\s", "", text):
        raise DocumentParseError("文档中没有可检测的文本内容")

    word_count, chinese, latin = count_words(text)
    if word_count == 0:
        raise DocumentParseError("文档中没有可计费的有效文字")
    if source_format == "pdf" and pages and len(text) < pages * 25:
        warnings.append("PDF 提取文本偏少，部分页面可能是图片，结果可能不完整")
    return ParsedDocument(
        text=text,
        paragraphs=paragraphs,
        char_count=len(text),
        char_count_no_space=len(re.sub(r"\s", "", text)),
        word_count=word_count,
        chinese_chars=chinese,
        latin_tokens=latin,
        source_format=source_format,
        page_count=pages,
        title_hint=extract_title_hint(paragraphs),
        warnings=warnings,
    )


def normalize_for_match(text: str) -> NormalizedText:
    """规范化文本用于相似度比对：保留中英文数字、转小写、去除空白与标点，并保留位置映射。"""
    chars: list[str] = []
    index_map: list[int] = []
    for idx, ch in enumerate(text):
        for sub in unicodedata.normalize("NFKC", ch):
            if sub.isalnum():
                chars.append(sub.lower())
                index_map.append(idx)
    return NormalizedText(original=text, norm="".join(chars), index_map=index_map)


def make_excerpt(text: str, start: int, end: int, context: int = 32, max_len: int = 260) -> tuple[str, int, int]:
    """生成命中片段摘录及高亮相对位置；不保存整篇原文。"""
    s = max(0, start - context)
    e = min(len(text), end + context)
    if e - s > max_len:
        # 优先保证命中主体在高亮附近
        core = text[start:end]
        if len(core) >= max_len:
            core = core[:max_len]
            excerpt = core
            return excerpt, 0, len(excerpt)
        left = max(0, (max_len - len(core)) // 2)
        s = max(s, start - left)
        e = min(len(text), s + max_len)
    excerpt = text[s:e]
    h_start = max(0, start - s)
    h_end = min(len(excerpt), end - s)
    # 去除开头结尾多余空白时同步调整高亮位置
    leading = len(excerpt) - len(excerpt.lstrip())
    if leading:
        excerpt = excerpt.lstrip()
        h_start = max(0, h_start - leading)
        h_end = max(0, h_end - leading)
    trailing = len(excerpt) - len(excerpt.rstrip())
    if trailing:
        excerpt = excerpt.rstrip()
        h_end = min(len(excerpt), h_end)
    if h_end <= h_start:
        h_end = min(len(excerpt), h_start + 1)
    return excerpt, h_start, h_end


def estimate_citation_rate(text_fragments: list[dict]) -> float:
    """估算引用率：命中内容中处于引号或规范引用标注内的字符占比（启发式，非官方口径）。"""
    total = 0
    cited = 0
    for frag in text_fragments:
        excerpt = frag.get("excerpt", "")
        start = int(frag.get("matchStart", 0))
        end = int(frag.get("matchEnd", 0))
        length = max(1, end - start)
        total += length
        matched = excerpt[start:end]
        if _CITATION_RE.search(matched) or _QUOTE_RE.search(excerpt):
            cited += length
            continue
        # 命中区间两端 24 字内出现引用标注，按引用处理
        window = excerpt[max(0, start - 24): min(len(excerpt), end + 24)]
        if _CITATION_RE.search(window) or _QUOTE_RE.search(window):
            cited += length
    if total == 0:
        return 0.0
    return round(min(100.0, cited / total * 100.0), 1)


def safe_text_preview(text: str, limit: int = 120) -> str:
    """用于日志/审计的截断摘要；不要传入未脱敏的正文。"""
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    return cleaned[:limit]