"""密码哈希、HMAC 访问令牌与敏感配置加密。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,190}\.[A-Za-z]{2,20}$")


class TokenError(ValueError):
    pass


def validate_email(email: str) -> str:
    cleaned = (email or "").strip().lower()
    if not EMAIL_RE.match(cleaned) or len(cleaned) > 254:
        raise ValueError("邮箱格式不正确")
    return cleaned


def validate_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < 8 or len(password) > 128:
        raise ValueError("密码长度需为 8–128 位")
    return password


def hash_password(password: str, *, iterations: int = 210_000) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "pbkdf2_sha256${}${}${}".format(
        iterations,
        base64.urlsafe_b64encode(salt).decode("ascii"),
        base64.urlsafe_b64encode(digest).decode("ascii"),
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iters, salt_b64, hash_b64 = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(hash_b64.encode("ascii"))
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iters))
        return hmac.compare_digest(digest, expected)
    except Exception:
        return False


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def create_access_token(user_id: int, role: str, secret_key: str, expire_minutes: int = 1440) -> str:
    now = int(time.time())
    header = {"alg": "HS256", "typ": "PWF"}
    payload = {"sub": int(user_id), "role": role, "iat": now, "exp": now + int(expire_minutes * 60)}
    h = _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p = _b64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h}.{p}".encode("ascii")
    sig = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h}.{p}.{_b64url(sig)}"


def decode_access_token(token: str, secret_key: str) -> dict[str, Any]:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise TokenError("令牌格式错误")
        h, p, s = parts
        signing_input = f"{h}.{p}".encode("ascii")
        expected = _b64url(hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest())
        if not hmac.compare_digest(expected, s):
            raise TokenError("令牌签名校验失败")
        header = json.loads(_b64url_decode(h))
        if header.get("alg") != "HS256":
            raise TokenError("不支持的令牌算法")
        payload = json.loads(_b64url_decode(p))
        if int(payload.get("exp", 0)) <= int(time.time()):
            raise TokenError("登录已过期，请重新登录")
        if not isinstance(payload.get("sub"), int):
            raise TokenError("令牌内容错误")
        return payload
    except TokenError:
        raise
    except Exception as exc:
        raise TokenError("令牌无效") from exc


def _fernet(secret_key: str) -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(secret_key.encode("utf-8")).digest())
    return Fernet(key)


def encrypt_secret(secret_key: str, value: str) -> str:
    if not value:
        return ""
    return _fernet(secret_key).encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(secret_key: str, token: str) -> str:
    if not token:
        return ""
    try:
        return _fernet(secret_key).decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


def mask_secret(value: str, *, visible: int = 4) -> str:
    if not value:
        return ""
    if len(value) <= visible:
        return "*" * len(value)
    return value[: min(2, visible)] + "***" + value[-visible:] if len(value) > visible + 2 else "***"