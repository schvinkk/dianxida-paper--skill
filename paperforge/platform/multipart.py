"""纯内存 multipart/form-data 解析（保证上传的论文原文不因框架临时文件而落盘）。"""
from __future__ import annotations

import re
from urllib.parse import unquote

from .services import ServiceError


async def read_limited_body(request, max_bytes: int) -> bytes:
    cl = request.headers.get("content-length")
    if cl:
        try:
            if int(cl) > max_bytes:
                raise ServiceError(f"上传内容过大，最大允许 {max_bytes / 1024 / 1024:.0f} MB", 413, "file_too_large")
        except ValueError:
            pass
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > max_bytes:
            raise ServiceError(f"上传内容过大，最大允许 {max_bytes / 1024 / 1024:.0f} MB", 413, "file_too_large")
        chunks.append(chunk)
    return b"".join(chunks)


def _parse_header_params(value: str) -> dict[str, str]:
    params: dict[str, str] = {}
    for m in re.finditer(r';\s*([A-Za-z0-9_\-]+\*?)\s*=\s*(?:"((?:[^"\\]|\\.)*)"|([^;]*))', value):
        key = m.group(1).lower()
        raw = m.group(2) if m.group(2) is not None else (m.group(3) or "").strip()
        raw = raw.replace('\\"', '"')
        params[key] = raw
    return params


def parse_multipart(body: bytes, content_type: str) -> tuple[dict[str, list[str]], dict[str, list[dict]]]:
    """返回 (fields, files)。fields: name -> [str]；files: name -> [{filename, contentType, data}]。"""
    m = re.search(r'boundary\s*=\s*(?:"([^"]+)"|([^;]+))', content_type or "", re.I)
    if not m:
        raise ServiceError("请求格式错误：需要 multipart/form-data", 400, "invalid_multipart")
    boundary = (m.group(1) or m.group(2) or "").strip().encode("latin-1")
    if not boundary or len(boundary) > 200:
        raise ServiceError("请求格式错误：multipart boundary 无效", 400, "invalid_multipart")
    delimiter = b"--" + boundary
    parts = body.split(delimiter)
    fields: dict[str, list[str]] = {}
    files: dict[str, list[dict]] = {}
    for part in parts[1:]:
        if part.startswith(b"--"):
            break
        if part.startswith(b"\r\n"):
            part = part[2:]
        elif part.startswith(b"\n"):
            part = part[1:]
        sep = part.find(b"\r\n\r\n")
        sep_len = 4
        if sep < 0:
            sep = part.find(b"\n\n")
            sep_len = 2
        if sep < 0:
            continue
        raw_headers = part[:sep].decode("utf-8", errors="replace")
        payload = part[sep + sep_len :]
        if payload.endswith(b"\r\n"):
            payload = payload[:-2]
        elif payload.endswith(b"\n"):
            payload = payload[:-1]
        disposition = ""
        part_ctype = ""
        for line in raw_headers.splitlines():
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            if k.strip().lower() == "content-disposition":
                disposition = v.strip()
            elif k.strip().lower() == "content-type":
                part_ctype = v.strip()
        if not disposition:
            continue
        params = _parse_header_params(disposition)
        name = params.get("name")
        if not name:
            continue
        if "filename" in params or "filename*" in params:
            filename = params.get("filename", "")
            if "filename*" in params:
                ext = params["filename*"]
                if "''" in ext:
                    charset, _, encoded = ext.partition("''")
                    try:
                        filename = unquote(encoded, encoding=charset or "utf-8", errors="replace")
                    except LookupError:
                        filename = unquote(encoded)
            files.setdefault(name, []).append({"filename": filename, "contentType": part_ctype, "data": payload})
        else:
            fields.setdefault(name, []).append(payload.decode("utf-8", errors="replace"))
    return fields, files


def field_one(fields: dict[str, list[str]], name: str, default: str | None = None) -> str | None:
    vals = fields.get(name)
    if not vals:
        return default
    return vals[0]


def file_one(files: dict[str, list[dict]], name: str) -> dict | None:
    vals = files.get(name)
    if not vals:
        return None
    return vals[0]


def parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def parse_json_field(value: str | None, name: str, default):
    import json

    if value is None or str(value).strip() == "":
        return default
    try:
        parsed = json.loads(value)
    except ValueError as exc:
        raise ServiceError(f"{name} 不是合法的 JSON", 400, "invalid_json") from exc
    return parsed