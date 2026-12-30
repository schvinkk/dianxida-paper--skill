"""支付适配层：Mock（本地演示）、易支付（微信/支付宝聚合）、微信支付 V3 Native、支付宝电脑网站支付。

安全要点：
- 支付回调必须验签，并校验订单号与金额；
- 幂等性由上层 pament_events 唯一约束 + 订单状态条件更新保证；
- 本模块不记录任何密钥/完整回调报文。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Mapping
from urllib.parse import parse_qsl, urlencode

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.x509 import load_pem_x509_certificate


class PaymentGatewayError(RuntimeError):
    """支付网关错误（消息可安全展示，不含密钥或完整报文）。"""


@dataclass
class PaymentCreation:
    gateway: str
    order_no: str
    amount_cents: int
    pay_method: str
    pay_url: str
    qr_text: str | None = None
    trade_no: str | None = None


@dataclass
class PaymentNotification:
    gateway: str
    order_no: str
    trade_no: str
    amount_cents: int
    event_id: str
    status: str = "success"
    raw_summary: dict | None = None


class PaymentGateway(ABC):
    name: str = "base"

    @abstractmethod
    def create_payment(
        self,
        *,
        order_no: str,
        amount_cents: int,
        subject: str,
        pay_method: str,
        notify_url: str,
        return_url: str,
    ) -> PaymentCreation:
        raise NotImplementedError

    @abstractmethod
    def verify_notify(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
        query: Mapping[str, str] | None = None,
    ) -> PaymentNotification:
        raise NotImplementedError

    @abstractmethod
    def refund(
        self,
        *,
        order_no: str,
        amount_cents: int,
        total_amount_cents: int,
        reason: str = "退款",
    ) -> dict:
        raise NotImplementedError


def _normalize_method(method: str) -> str:
    m = (method or "").strip().lower()
    if m in ("wechat", "weixin", "wxpay", "wx", "微信", "微信支付"):
        return "wechat"
    if m in ("alipay", "ali", "支付宝"):
        return "alipay"
    raise PaymentGatewayError("仅支持微信支付或支付宝")


def _yuan(amount_cents: int) -> str:
    return f"{Decimal(amount_cents) / Decimal(100):.2f}"


def _yuan_to_cents(value: Any) -> int:
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise PaymentGatewayError("支付金额格式异常") from exc
    cents = int((dec * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if cents <= 0:
        raise PaymentGatewayError("支付金额必须大于 0")
    return cents


def _headers_lower(headers: Mapping[str, str]) -> dict[str, str]:
    return {str(k).lower(): str(v) for k, v in headers.items()}


# ---------------------------------------------------------------------------
# Mock Gateway
# ---------------------------------------------------------------------------


def make_mock_signature(order_no: str, trade_no: str, amount_cents: int, secret: str) -> str:
    msg = f"{order_no}|{trade_no}|{amount_cents}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


class MockPaymentGateway(PaymentGateway):
    """本地演示支付：不产生真实扣款，但回调仍然使用 HMAC 验签，流程与真实网关一致。"""

    name = "mock"

    def __init__(self, secret: str | None = None):
        self.secret = secret or os.getenv("PAPERFORGE_MOCK_PAY_SECRET", "paperforge-mock-secret")

    def create_payment(
        self,
        *,
        order_no: str,
        amount_cents: int,
        subject: str,
        pay_method: str,
        notify_url: str,
        return_url: str,
    ) -> PaymentCreation:
        method = _normalize_method(pay_method)
        return PaymentCreation(
            gateway=self.name,
            order_no=order_no,
            amount_cents=amount_cents,
            pay_method=method,
            pay_url=f"/pay/mock/{order_no}",
            qr_text=f"paperforge-mock://pay/{order_no}?amount={amount_cents}",
        )

    def verify_notify(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
        query: Mapping[str, str] | None = None,
    ) -> PaymentNotification:
        try:
            data = json.loads(body.decode("utf-8"))
        except Exception as exc:
            raise PaymentGatewayError("回调报文格式错误") from exc
        order_no = str(data.get("orderNo") or "")
        trade_no = str(data.get("tradeNo") or "")
        try:
            amount_cents = int(data.get("amountCents"))
        except (TypeError, ValueError) as exc:
            raise PaymentGatewayError("回调金额格式错误") from exc
        sign = str(data.get("sign") or "")
        expected = make_mock_signature(order_no, trade_no, amount_cents, self.secret)
        if not order_no or not trade_no or not hmac.compare_digest(sign, expected):
            raise PaymentGatewayError("支付回调验签失败")
        return PaymentNotification(
            gateway=self.name,
            order_no=order_no,
            trade_no=trade_no,
            amount_cents=amount_cents,
            event_id=f"mock:{trade_no}",
            status="success",
        )

    def refund(
        self,
        *,
        order_no: str,
        amount_cents: int,
        total_amount_cents: int,
        reason: str = "退款",
    ) -> dict:
        if amount_cents <= 0 or amount_cents > total_amount_cents:
            raise PaymentGatewayError("退款金额超出订单金额")
        return {
            "gateway": self.name,
            "status": "succeeded",
            "refundId": f"mock-refund-{uuid.uuid4().hex[:12]}",
            "amountCents": amount_cents,
        }


# ---------------------------------------------------------------------------
# 易支付（EPay）聚合网关：一个密钥同时支持微信/支付宝
# ---------------------------------------------------------------------------


def _epay_sign(params: Mapping[str, Any], key: str) -> str:
    filtered = {k: str(v) for k, v in params.items() if k not in ("sign", "sign_type") and v is not None and str(v) != ""}
    content = "&".join(f"{k}={filtered[k]}" for k in sorted(filtered))
    return hashlib.md5((content + key).encode("utf-8")).hexdigest()


class EpayGateway(PaymentGateway):
    name = "epay"

    def __init__(
        self,
        pid: str,
        key: str,
        base_url: str = "https://pay.example.com",
        *,
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ):
        if not pid or not key:
            raise PaymentGatewayError("易支付配置缺失：EPAY_PID / EPAY_KEY")
        self.pid = pid
        self.key = key
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def create_payment(
        self,
        *,
        order_no: str,
        amount_cents: int,
        subject: str,
        pay_method: str,
        notify_url: str,
        return_url: str,
    ) -> PaymentCreation:
        method = _normalize_method(pay_method)
        params: dict[str, Any] = {
            "pid": self.pid,
            "type": "wxpay" if method == "wechat" else "alipay",
            "out_trade_no": order_no,
            "notify_url": notify_url,
            "return_url": return_url,
            "name": subject[:60],
            "money": _yuan(amount_cents),
        }
        params["sign"] = _epay_sign(params, self.key)
        params["sign_type"] = "MD5"
        pay_url = f"{self.base_url}/submit.php?{urlencode(params)}"
        return PaymentCreation(
            gateway=self.name,
            order_no=order_no,
            amount_cents=amount_cents,
            pay_method=method,
            pay_url=pay_url,
        )

    def verify_notify(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
        query: Mapping[str, str] | None = None,
    ) -> PaymentNotification:
        data: dict[str, str] = dict(query or {})
        if body:
            ctype = _headers_lower(headers).get("content-type", "")
            text = body.decode("utf-8", errors="ignore")
            if "json" in ctype:
                try:
                    loaded = json.loads(text)
                    if isinstance(loaded, dict):
                        data.update({k: str(v) for k, v in loaded.items()})
                except Exception as exc:
                    raise PaymentGatewayError("回调报文格式错误") from exc
            elif text:
                for k, v in parse_qsl(text, keep_blank_values=True):
                    data[k] = v
        sign = data.get("sign", "")
        if not sign or not hmac.compare_digest(sign.lower(), _epay_sign(data, self.key).lower()):
            raise PaymentGatewayError("易支付回调验签失败")
        if data.get("trade_status") not in ("TRADE_SUCCESS",):
            return PaymentNotification(
                gateway=self.name,
                order_no=str(data.get("out_trade_no") or ""),
                trade_no=str(data.get("trade_no") or ""),
                amount_cents=0,
                event_id=f"epay:{data.get('trade_no', '')}",
                status="ignored",
            )
        order_no = data.get("out_trade_no") or ""
        trade_no = data.get("trade_no") or ""
        if not order_no or not trade_no:
            raise PaymentGatewayError("回调缺少订单号")
        try:
            amount_cents = _yuan_to_cents(data.get("money"))
        except PaymentGatewayError:
            raise
        if data.get("pid") and str(data.get("pid")) != self.pid:
            raise PaymentGatewayError("回调商户号不匹配")
        return PaymentNotification(
            gateway=self.name,
            order_no=order_no,
            trade_no=trade_no,
            amount_cents=amount_cents,
            event_id=f"epay:{trade_no}",
            status="success",
        )

    def refund(
        self,
        *,
        order_no: str,
        amount_cents: int,
        total_amount_cents: int,
        reason: str = "退款",
    ) -> dict:
        if amount_cents <= 0 or amount_cents > total_amount_cents:
            raise PaymentGatewayError("退款金额超出订单金额")
        params: dict[str, Any] = {
            "act": "refund",
            "pid": self.pid,
            "key": self.key,
            "out_trade_no": order_no,
            "money": _yuan(amount_cents),
        }
        try:
            resp = self._client.post(f"{self.base_url}/api.php", data=params)
            payload = resp.json()
        except Exception as exc:
            raise PaymentGatewayError("易支付退款接口调用失败") from exc
        if resp.status_code >= 400 or int(payload.get("code", 1)) != 1:
            raise PaymentGatewayError("易支付退款失败：" + str(payload.get("msg", "上游拒绝"))[:80])
        return {"gateway": self.name, "status": "succeeded", "refundId": str(payload.get("trade_no", "")), "amountCents": amount_cents}


# ---------------------------------------------------------------------------
# 微信支付 V3 Native
# ---------------------------------------------------------------------------


def _load_private_key(pem_or_path: str):
    raw = pem_or_path.strip()
    if not raw.startswith("-----BEGIN"):
        try:
            with open(raw, "r", encoding="utf-8") as f:
                raw = f.read()
        except OSError as exc:
            raise PaymentGatewayError("无法读取微信支付商户私钥文件") from exc
    try:
        return serialization.load_pem_private_key(raw.encode("utf-8"), password=None)
    except Exception as exc:
        raise PaymentGatewayError("微信支付商户私钥格式错误") from exc


def _load_public_key(pem_or_path: str):
    raw = pem_or_path.strip()
    if not raw.startswith("-----BEGIN"):
        try:
            with open(raw, "r", encoding="utf-8") as f:
                raw = f.read()
        except OSError as exc:
            raise PaymentGatewayError("无法读取微信支付平台证书/公钥文件") from exc
    try:
        if "BEGIN CERTIFICATE" in raw:
            cert = load_pem_x509_certificate(raw.encode("utf-8"))
            return cert.public_key()
        return serialization.load_pem_public_key(raw.encode("utf-8"))
    except Exception as exc:
        raise PaymentGatewayError("微信支付平台证书/公钥格式错误") from exc


def _rsa_sign_sha256(private_key, message: str) -> str:
    sig = private_key.sign(message.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
    return base64.b64encode(sig).decode("ascii")


def _rsa_verify_sha256(public_key, message: str, signature_b64: str) -> bool:
    try:
        public_key.verify(base64.b64decode(signature_b64), message.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
        return True
    except (InvalidSignature, ValueError):
        return False


class WechatPayV3Gateway(PaymentGateway):
    name = "wechat"

    def __init__(
        self,
        *,
        mchid: str,
        appid: str,
        serial_no: str,
        private_key_pem: str,
        api_v3_key: str,
        platform_cert_pem: str,
        base_url: str = "https://api.mch.weixin.qq.com",
        timeout: float = 12.0,
        transport: httpx.BaseTransport | None = None,
        max_clock_skew: int = 600,
    ):
        if not all([mchid, appid, serial_no, private_key_pem, api_v3_key, platform_cert_pem]):
            raise PaymentGatewayError("微信支付配置缺失（mchid/appid/serial_no/private_key/api_v3_key/platform_cert）")
        if len(api_v3_key.encode("utf-8")) != 32:
            raise PaymentGatewayError("微信支付 APIv3 密钥必须为 32 字节")
        self.mchid = mchid
        self.appid = appid
        self.serial_no = serial_no
        self.api_v3_key = api_v3_key.encode("utf-8")
        self.private_key = _load_private_key(private_key_pem)
        self.platform_public_key = _load_public_key(platform_cert_pem)
        self.base_url = base_url.rstrip("/")
        self.max_clock_skew = max_clock_skew
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def _authorization(self, method: str, url_path: str, body: str) -> str:
        ts = str(int(time.time()))
        nonce = secrets.token_hex(16)
        message = f"{method}\n{url_path}\n{ts}\n{nonce}\n{body}\n"
        signature = _rsa_sign_sha256(self.private_key, message)
        return (
            f'WECHATPAY2-SHA256-RSA2048 mchid="{self.mchid}",nonce_str="{nonce}",'
            f'signature="{signature}",timestamp="{ts}",serial_no="{self.serial_no}"'
        )

    def _verify_wechat_headers(self, headers: Mapping[str, str], body: bytes) -> bool:
        h = _headers_lower(headers)
        ts = h.get("wechatpay-timestamp", "")
        nonce = h.get("wechatpay-nonce", "")
        sig = h.get("wechatpay-signature", "")
        if not (ts and nonce and sig):
            return False
        try:
            if abs(int(time.time()) - int(ts)) > self.max_clock_skew:
                return False
        except ValueError:
            return False
        message = f"{ts}\n{nonce}\n{body.decode('utf-8')}\n"
        return _rsa_verify_sha256(self.platform_public_key, message, sig)

    def create_payment(
        self,
        *,
        order_no: str,
        amount_cents: int,
        subject: str,
        pay_method: str,
        notify_url: str,
        return_url: str,
    ) -> PaymentCreation:
        method = _normalize_method(pay_method)
        if method != "wechat":
            raise PaymentGatewayError("微信支付网关仅支持微信支付")
        url_path = "/v3/pay/transactions/native"
        payload = {
            "appid": self.appid,
            "mchid": self.mchid,
            "description": subject[:120],
            "out_trade_no": order_no,
            "notify_url": notify_url,
            "amount": {"total": int(amount_cents), "currency": "CNY"},
        }
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        headers = {
            "Authorization": self._authorization("POST", url_path, body),
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "PaperForge/1.0",
        }
        try:
            resp = self._client.post(self.base_url + url_path, content=body.encode("utf-8"), headers=headers)
            data = resp.json()
        except Exception as exc:
            raise PaymentGatewayError("微信支付下单接口调用失败") from exc
        if resp.status_code >= 400 or not data.get("code_url"):
            msg = str(data.get("message") or data.get("code") or "上游拒绝")[:100]
            raise PaymentGatewayError("微信支付下单失败：" + msg)
        return PaymentCreation(
            gateway=self.name,
            order_no=order_no,
            amount_cents=amount_cents,
            pay_method="wechat",
            pay_url=f"/pay/wechat/{order_no}",
            qr_text=str(data["code_url"]),
        )

    def verify_notify(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
        query: Mapping[str, str] | None = None,
    ) -> PaymentNotification:
        if not self._verify_wechat_headers(headers, body):
            raise PaymentGatewayError("微信支付回调验签失败")
        try:
            payload = json.loads(body.decode("utf-8"))
            resource = payload["resource"]
            if resource.get("algorithm") != "AEAD_AES_256_GCM":
                raise PaymentGatewayError("不支持的微信支付回调加密算法")
            ciphertext = base64.b64decode(resource["ciphertext"])
            nonce = str(resource["nonce"]).encode("utf-8")
            aad = str(resource.get("associated_data") or "").encode("utf-8")
            plain = AESGCM(self.api_v3_key).decrypt(nonce, ciphertext, aad)
            tx = json.loads(plain.decode("utf-8"))
        except PaymentGatewayError:
            raise
        except Exception as exc:
            raise PaymentGatewayError("微信支付回调解密失败") from exc
        if payload.get("event_type") not in ("TRANSACTION.SUCCESS",):
            return PaymentNotification(
                gateway=self.name,
                order_no=str(tx.get("out_trade_no") or ""),
                trade_no=str(tx.get("transaction_id") or ""),
                amount_cents=0,
                event_id=str(payload.get("id") or tx.get("transaction_id") or ""),
                status="ignored",
            )
        if tx.get("trade_state") != "SUCCESS":
            raise PaymentGatewayError("微信支付交易状态非成功")
        order_no = str(tx.get("out_trade_no") or "")
        trade_no = str(tx.get("transaction_id") or "")
        if not order_no or not trade_no:
            raise PaymentGatewayError("微信支付回调缺少订单号")
        try:
            amount_cents = int(tx["amount"]["total"])
        except Exception as exc:
            raise PaymentGatewayError("微信支付回调金额格式错误") from exc
        if tx.get("mchid") and tx.get("mchid") != self.mchid:
            raise PaymentGatewayError("微信支付回调商户号不匹配")
        if tx.get("appid") and tx.get("appid") != self.appid:
            raise PaymentGatewayError("微信支付回调应用号不匹配")
        return PaymentNotification(
            gateway=self.name,
            order_no=order_no,
            trade_no=trade_no,
            amount_cents=amount_cents,
            event_id=str(payload.get("id") or f"wechat:{trade_no}"),
            status="success",
        )

    def refund(
        self,
        *,
        order_no: str,
        amount_cents: int,
        total_amount_cents: int,
        reason: str = "退款",
    ) -> dict:
        if amount_cents <= 0 or amount_cents > total_amount_cents:
            raise PaymentGatewayError("退款金额超出订单金额")
        url_path = "/v3/refund/domestic/refunds"
        payload = {
            "out_trade_no": order_no,
            "out_refund_no": f"RF{uuid.uuid4().hex[:24]}",
            "reason": reason[:80],
            "amount": {"refund": int(amount_cents), "total": int(total_amount_cents), "currency": "CNY"},
        }
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        headers = {
            "Authorization": self._authorization("POST", url_path, body),
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "PaperForge/1.0",
        }
        try:
            resp = self._client.post(self.base_url + url_path, content=body.encode("utf-8"), headers=headers)
            data = resp.json()
        except Exception as exc:
            raise PaymentGatewayError("微信支付退款接口调用失败") from exc
        if resp.status_code >= 400:
            raise PaymentGatewayError("微信支付退款失败：" + str(data.get("message") or data.get("code") or "上游拒绝")[:100])
        return {
            "gateway": self.name,
            "status": str(data.get("status", "PROCESSING")).lower(),
            "refundId": str(data.get("refund_id", "")),
            "amountCents": amount_cents,
        }


# ---------------------------------------------------------------------------
# 支付宝电脑网站支付
# ---------------------------------------------------------------------------


def _alipay_sign_content(params: Mapping[str, Any], *, exclude_sign_type: bool) -> str:
    excluded = {"sign"}
    if exclude_sign_type:
        excluded.add("sign_type")
    items = []
    for k in sorted(params):
        if k in excluded:
            continue
        v = params[k]
        if v is None or str(v) == "":
            continue
        items.append(f"{k}={v}")
    return "&".join(items)


class AlipayGateway(PaymentGateway):
    name = "alipay"

    def __init__(
        self,
        *,
        app_id: str,
        private_key_pem: str,
        alipay_public_key_pem: str,
        gateway_url: str = "https://openapi.alipay.com/gateway.do",
        timeout: float = 12.0,
        transport: httpx.BaseTransport | None = None,
    ):
        if not all([app_id, private_key_pem, alipay_public_key_pem]):
            raise PaymentGatewayError("支付宝配置缺失（app_id/private_key/alipay_public_key）")
        self.app_id = app_id
        self.private_key = _load_private_key(private_key_pem)
        self.alipay_public_key = _load_public_key(alipay_public_key_pem)
        self.gateway_url = gateway_url
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def _sign(self, params: Mapping[str, Any], *, exclude_sign_type: bool) -> str:
        content = _alipay_sign_content(params, exclude_sign_type=exclude_sign_type)
        return _rsa_sign_sha256(self.private_key, content)

    def _base_params(self, method: str, biz_content: dict) -> dict[str, str]:
        now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
        return {
            "app_id": self.app_id,
            "method": method,
            "format": "JSON",
            "charset": "utf-8",
            "sign_type": "RSA2",
            "timestamp": now,
            "version": "1.0",
            "biz_content": json.dumps(biz_content, ensure_ascii=False, separators=(",", ":")),
        }

    def create_payment(
        self,
        *,
        order_no: str,
        amount_cents: int,
        subject: str,
        pay_method: str,
        notify_url: str,
        return_url: str,
    ) -> PaymentCreation:
        method = _normalize_method(pay_method)
        if method != "alipay":
            raise PaymentGatewayError("支付宝网关仅支持支付宝支付")
        params = self._base_params(
            "alipay.trade.page.pay",
            {
                "out_trade_no": order_no,
                "total_amount": _yuan(amount_cents),
                "subject": subject[:120],
                "product_code": "FAST_INSTANT_TRADE_PAY",
            },
        )
        params["notify_url"] = notify_url
        params["return_url"] = return_url
        params["sign"] = self._sign(params, exclude_sign_type=False)
        pay_url = f"{self.gateway_url}?{urlencode(params)}"
        return PaymentCreation(
            gateway=self.name,
            order_no=order_no,
            amount_cents=amount_cents,
            pay_method="alipay",
            pay_url=pay_url,
        )

    def verify_notify(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
        query: Mapping[str, str] | None = None,
    ) -> PaymentNotification:
        data: dict[str, str] = dict(query or {})
        if body:
            text = body.decode("utf-8", errors="ignore")
            for k, v in parse_qsl(text, keep_blank_values=True):
                data[k] = v
        sign = data.get("sign", "")
        if not sign:
            raise PaymentGatewayError("支付宝回调缺少签名")
        content = _alipay_sign_content(data, exclude_sign_type=True)
        if not _rsa_verify_sha256(self.alipay_public_key, content, sign):
            raise PaymentGatewayError("支付宝回调验签失败")
        if data.get("app_id") and data.get("app_id") != self.app_id:
            raise PaymentGatewayError("支付宝回调应用号不匹配")
        if data.get("trade_status") not in ("TRADE_SUCCESS", "TRADE_FINISHED"):
            return PaymentNotification(
                gateway=self.name,
                order_no=str(data.get("out_trade_no") or ""),
                trade_no=str(data.get("trade_no") or ""),
                amount_cents=0,
                event_id=f"alipay:{data.get('trade_no', '')}",
                status="ignored",
            )
        order_no = data.get("out_trade_no") or ""
        trade_no = data.get("trade_no") or ""
        if not order_no or not trade_no:
            raise PaymentGatewayError("支付宝回调缺少订单号")
        amount_cents = _yuan_to_cents(data.get("total_amount"))
        return PaymentNotification(
            gateway=self.name,
            order_no=order_no,
            trade_no=trade_no,
            amount_cents=amount_cents,
            event_id=f"alipay:{trade_no}",
            status="success",
        )

    def refund(
        self,
        *,
        order_no: str,
        amount_cents: int,
        total_amount_cents: int,
        reason: str = "退款",
    ) -> dict:
        if amount_cents <= 0 or amount_cents > total_amount_cents:
            raise PaymentGatewayError("退款金额超出订单金额")
        biz = {
            "out_trade_no": order_no,
            "refund_amount": _yuan(amount_cents),
            "out_request_no": f"RF{uuid.uuid4().hex[:20]}",
            "refund_reason": reason[:80],
        }
        params = self._base_params("alipay.trade.refund", biz)
        params["sign"] = self._sign(params, exclude_sign_type=False)
        try:
            resp = self._client.post(self.gateway_url, data=params)
            payload = resp.json()
        except Exception as exc:
            raise PaymentGatewayError("支付宝退款接口调用失败") from exc
        body = payload.get("alipay_trade_refund_response") if isinstance(payload, dict) else None
        if not isinstance(body, dict) or body.get("code") != "10000":
            msg = str((body or {}).get("sub_msg") or (body or {}).get("msg") or "上游拒绝")[:100]
            raise PaymentGatewayError("支付宝退款失败：" + msg)
        return {
            "gateway": self.name,
            "status": "succeeded",
            "refundId": str(body.get("trade_no", "")),
            "amountCents": amount_cents,
        }


def _env_pem(value_env: str, path_env: str) -> str:
    pem = os.getenv(value_env, "").strip()
    if pem:
        return pem.replace("\\n", "\n")
    path = os.getenv(path_env, "").strip()
    if path:
        return path
    return ""


def build_payment_gateway(mode: str | None = None) -> PaymentGateway:
    name = (mode or os.getenv("PAPERFORGE_PAYMENT_GATEWAY", "mock")).strip().lower()
    if name == "mock":
        return MockPaymentGateway()
    if name == "epay":
        return EpayGateway(
            pid=os.getenv("PAPERFORGE_EPAY_PID", "").strip(),
            key=os.getenv("PAPERFORGE_EPAY_KEY", "").strip(),
            base_url=os.getenv("PAPERFORGE_EPAY_URL", "https://pay.example.com").strip(),
        )
    if name in ("wechat", "weixin", "wxpay"):
        return WechatPayV3Gateway(
            mchid=os.getenv("PAPERFORGE_WECHAT_MCHID", "").strip(),
            appid=os.getenv("PAPERFORGE_WECHAT_APPID", "").strip(),
            serial_no=os.getenv("PAPERFORGE_WECHAT_SERIAL_NO", "").strip(),
            private_key_pem=_env_pem("PAPERFORGE_WECHAT_PRIVATE_KEY_PEM", "PAPERFORGE_WECHAT_PRIVATE_KEY_PATH"),
            api_v3_key=os.getenv("PAPERFORGE_WECHAT_API_V3_KEY", "").strip(),
            platform_cert_pem=_env_pem("PAPERFORGE_WECHAT_PLATFORM_CERT_PEM", "PAPERFORGE_WECHAT_PLATFORM_CERT_PATH"),
        )
    if name == "alipay":
        return AlipayGateway(
            app_id=os.getenv("PAPERFORGE_ALIPAY_APP_ID", "").strip(),
            private_key_pem=_env_pem("PAPERFORGE_ALIPAY_PRIVATE_KEY_PEM", "PAPERFORGE_ALIPAY_PRIVATE_KEY_PATH"),
            alipay_public_key_pem=_env_pem("PAPERFORGE_ALIPAY_PUBLIC_KEY_PEM", "PAPERFORGE_ALIPAY_PUBLIC_KEY_PATH"),
        )
    raise PaymentGatewayError(f"不支持的支付网关：{name}")