from __future__ import annotations

import base64
import hashlib
import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from paperforge.providers.paperpass import (
    MockPaperPassProvider,
    PaperPassClient,
    PaperPassError,
    assert_no_cnki,
    build_paperpass_provider,
)
from paperforge.providers.payments import (
    AlipayGateway,
    EpayGateway,
    MockPaymentGateway,
    PaymentGatewayError,
    WechatPayV3Gateway,
    _alipay_sign_content,
    _epay_sign,
    _rsa_sign_sha256,
    _rsa_verify_sha256,
    build_payment_gateway,
    make_mock_signature,
)


def _pem_pair() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    pub = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return priv, pub


def test_mock_gateway_signature_refund_and_validation():
    gw = MockPaymentGateway("sec")
    creation = gw.create_payment(order_no="PF1", amount_cents=990, subject="查重", pay_method="wechat", notify_url="http://x/n", return_url="http://x/r")
    assert creation.pay_url == "/pay/mock/PF1" and creation.qr_text.startswith("paperforge-mock://")
    with pytest.raises(PaymentGatewayError):
        gw.create_payment(order_no="PF1", amount_cents=10, subject="x", pay_method="bitcoin", notify_url="n", return_url="r")

    body = json.dumps({"orderNo": "PF1", "tradeNo": "T1", "amountCents": 990, "sign": make_mock_signature("PF1", "T1", 990, "sec")}).encode()
    n = gw.verify_notify(headers={}, body=body)
    assert n.order_no == "PF1" and n.amount_cents == 990 and n.status == "success" and n.event_id == "mock:T1"
    tampered = json.dumps({"orderNo": "PF1", "tradeNo": "T1", "amountCents": 991, "sign": make_mock_signature("PF1", "T1", 990, "sec")}).encode()
    with pytest.raises(PaymentGatewayError):
        gw.verify_notify(headers={}, body=tampered)
    with pytest.raises(PaymentGatewayError):
        gw.verify_notify(headers={}, body=b"not json")
    refund = gw.refund(order_no="PF1", amount_cents=500, total_amount_cents=990)
    assert refund["status"] == "succeeded" and refund["amountCents"] == 500 and refund["refundId"].startswith("mock-refund-")
    with pytest.raises(PaymentGatewayError):
        gw.refund(order_no="PF1", amount_cents=1000, total_amount_cents=990)
    with pytest.raises(PaymentGatewayError):
        gw.refund(order_no="PF1", amount_cents=0, total_amount_cents=990)


def test_epay_sign_notify_and_refund():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.content.decode()
        return httpx.Response(200, json={"code": 1, "msg": "ok", "trade_no": "RF1"})

    gw = EpayGateway("1001", "epaykey", base_url="https://pay.example.test", transport=httpx.MockTransport(handler))
    creation = gw.create_payment(order_no="PF2", amount_cents=1250, subject="论文检测", pay_method="alipay", notify_url="http://x/n", return_url="http://x/r")
    qs = {k: v[0] for k, v in parse_qs(urlparse(creation.pay_url).query).items()}
    assert qs["pid"] == "1001" and qs["type"] == "alipay" and qs["money"] == "12.50" and qs["sign_type"] == "MD5"
    assert qs["sign"] == _epay_sign(qs, "epaykey")

    notify = {
        "pid": "1001",
        "out_trade_no": "PF2",
        "trade_no": "EP-T1",
        "money": "12.50",
        "trade_status": "TRADE_SUCCESS",
    }
    notify["sign"] = _epay_sign(notify, "epaykey")
    body = "&".join(f"{k}={v}" for k, v in notify.items()).encode()
    n = gw.verify_notify(headers={"Content-Type": "application/x-www-form-urlencoded"}, body=body)
    assert n.status == "success" and n.amount_cents == 1250 and n.order_no == "PF2"
    bad = dict(notify, money="12.49")
    with pytest.raises(PaymentGatewayError):
        gw.verify_notify(headers={}, body="&".join(f"{k}={v}" for k, v in bad.items()).encode())
    ignored = {
        "pid": "1001",
        "out_trade_no": "PF2",
        "trade_no": "EP-T2",
        "money": "12.50",
        "trade_status": "WAIT_BUYER_PAY",
    }
    ignored["sign"] = _epay_sign(ignored, "epaykey")
    n2 = gw.verify_notify(headers={}, body="&".join(f"{k}={v}" for k, v in ignored.items()).encode())
    assert n2.status == "ignored" and n2.amount_cents == 0
    # JSON 回调
    n3 = gw.verify_notify(headers={"Content-Type": "application/json"}, body=json.dumps(notify).encode())
    assert n3.status == "success"
    # 商户号不匹配
    wrong_pid = dict(notify, pid="9999")
    wrong_pid["sign"] = _epay_sign(wrong_pid, "epaykey")
    with pytest.raises(PaymentGatewayError):
        gw.verify_notify(headers={}, body=json.dumps(wrong_pid).encode())

    r = gw.refund(order_no="PF2", amount_cents=1250, total_amount_cents=1250)
    assert r["status"] == "succeeded" and r["refundId"] == "RF1"
    assert "act=refund" in seen["body"] and "money=12.50" in seen["body"]
    with pytest.raises(PaymentGatewayError):
        gw.refund(order_no="PF2", amount_cents=1300, total_amount_cents=1250)
    with pytest.raises(PaymentGatewayError):
        EpayGateway("", "k")


def test_wechat_v3_payment_notify_refund_end_to_end():
    merchant_priv, merchant_pub = _pem_pair()
    platform_priv, platform_pub = _pem_pair()
    api_v3_key = "0123456789abcdef0123456789abcdef"
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization", "")
        captured["body"] = request.content.decode()
        if request.url.path.endswith("/native"):
            return httpx.Response(200, json={"code_url": "weixin://wxpay/bizpayurl?pr=test"})
        if request.url.path.endswith("/refunds"):
            return httpx.Response(200, json={"status": "PROCESSING", "refund_id": "WXREF1"})
        return httpx.Response(404, json={})

    gw = WechatPayV3Gateway(
        mchid="1900000001",
        appid="wxappid01",
        serial_no="SERIAL123",
        private_key_pem=merchant_priv,
        api_v3_key=api_v3_key,
        platform_cert_pem=platform_pub,
        base_url="https://wx.example.test",
        transport=httpx.MockTransport(handler),
    )
    creation = gw.create_payment(order_no="PF3", amount_cents=2500, subject="查重订单", pay_method="wechat", notify_url="http://x/n", return_url="http://x/r")
    assert creation.qr_text == "weixin://wxpay/bizpayurl?pr=test" and creation.pay_url == "/pay/wechat/PF3"
    # 验证商户请求签名
    auth = captured["auth"]
    assert auth.startswith("WECHATPAY2-SHA256-RSA2048 ")
    parts = dict(p.split("=", 1) for p in auth.split(" ", 1)[1].split(","))
    parts = {k: v.strip('"') for k, v in parts.items()}
    assert parts["mchid"] == "1900000001" and parts["serial_no"] == "SERIAL123"
    message = f"POST\n/v3/pay/transactions/native\n{parts['timestamp']}\n{parts['nonce_str']}\n{captured['body']}\n"
    assert _rsa_verify_sha256(serialization.load_pem_public_key(merchant_pub.encode()), message, parts["signature"])
    with pytest.raises(PaymentGatewayError):
        gw.create_payment(order_no="PF3", amount_cents=100, subject="x", pay_method="alipay", notify_url="n", return_url="r")

    # 构造回调：平台私钥签名 headers + APIv3 key 加密 resource
    tx = {"out_trade_no": "PF3", "transaction_id": "WXTX001", "trade_state": "SUCCESS", "amount": {"total": 2500}, "mchid": "1900000001", "appid": "wxappid01"}
    nonce = b"0123456789ab"
    aad = b"transaction"
    ciphertext = AESGCM(api_v3_key.encode()).encrypt(nonce, json.dumps(tx).encode(), aad)
    event = {
        "id": "EV-WX-001",
        "event_type": "TRANSACTION.SUCCESS",
        "resource": {"algorithm": "AEAD_AES_256_GCM", "ciphertext": base64.b64encode(ciphertext).decode(), "nonce": nonce.decode(), "associated_data": aad.decode()},
    }
    body = json.dumps(event).encode()
    ts = str(int(time.time()))
    h_nonce = "hdr-nonce-1"
    sig = _rsa_sign_sha256(serialization.load_pem_private_key(platform_priv.encode(), password=None), f"{ts}\n{h_nonce}\n{body.decode()}\n")
    headers = {"Wechatpay-Timestamp": ts, "Wechatpay-Nonce": h_nonce, "Wechatpay-Signature": sig, "Wechatpay-Serial": "PLAT1"}
    n = gw.verify_notify(headers=headers, body=body)
    assert n.status == "success" and n.order_no == "PF3" and n.amount_cents == 2500 and n.event_id == "EV-WX-001"
    with pytest.raises(PaymentGatewayError):
        gw.verify_notify(headers=dict(headers, **{"Wechatpay-Signature": "bad"}), body=body)
    with pytest.raises(PaymentGatewayError):
        gw.verify_notify(headers=dict(headers, **{"Wechatpay-Timestamp": str(int(ts) - 9999)}), body=body)
    # 篡改密文（密文无法解密 → 验签后解密失败）
    bad_event = json.loads(body)
    bad_event["resource"]["ciphertext"] = base64.b64encode(b"tampered-ciphertext-not-valid").decode()
    bad_body = json.dumps(bad_event).encode()
    bad_sig = _rsa_sign_sha256(serialization.load_pem_private_key(platform_priv.encode(), password=None), f"{ts}\n{h_nonce}\n{bad_body.decode()}\n")
    with pytest.raises(PaymentGatewayError):
        gw.verify_notify(headers=dict(headers, **{"Wechatpay-Signature": bad_sig}), body=bad_body)
    # 网关只负责解密与验签；金额与订单是否一致由业务层校验
    amount_event = json.loads(body)
    amount_event["resource"]["ciphertext"] = base64.b64encode(AESGCM(api_v3_key.encode()).encrypt(nonce, json.dumps(dict(tx, amount={"total": 1})).encode(), aad)).decode()
    amount_body = json.dumps(amount_event).encode()
    amount_sig = _rsa_sign_sha256(serialization.load_pem_private_key(platform_priv.encode(), password=None), f"{ts}\n{h_nonce}\n{amount_body.decode()}\n")
    n_bad_amount = gw.verify_notify(headers=dict(headers, **{"Wechatpay-Signature": amount_sig}), body=amount_body)
    assert n_bad_amount.amount_cents == 1  # 业务层 process_payment_notification 会以 amount_mismatch 拒绝

    refund = gw.refund(order_no="PF3", amount_cents=1000, total_amount_cents=2500, reason="部分退款")
    assert refund["gateway"] == "wechat" and refund["refundId"] == "WXREF1" and refund["amountCents"] == 1000
    with pytest.raises(PaymentGatewayError):
        WechatPayV3Gateway(mchid="m", appid="a", serial_no="s", private_key_pem=merchant_priv, api_v3_key="short", platform_cert_pem=platform_pub)
    with pytest.raises(PaymentGatewayError):
        WechatPayV3Gateway(mchid="", appid="a", serial_no="s", private_key_pem=merchant_priv, api_v3_key=api_v3_key, platform_cert_pem=platform_pub)


def test_alipay_create_notify_and_refund():
    merchant_priv, merchant_pub = _pem_pair()
    alipay_priv, alipay_pub = _pem_pair()
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.content.decode()
        return httpx.Response(200, json={"alipay_trade_refund_response": {"code": "10000", "trade_no": "ALIREF1"}})

    gw = AlipayGateway(
        app_id="2021000001",
        private_key_pem=merchant_priv,
        alipay_public_key_pem=alipay_pub,
        gateway_url="https://alipay.example.test/gateway.do",
        transport=httpx.MockTransport(handler),
    )
    creation = gw.create_payment(order_no="PF4", amount_cents=880, subject="论文工坊", pay_method="alipay", notify_url="http://x/n", return_url="http://x/r")
    qs = {k: v[0] for k, v in parse_qs(urlparse(creation.pay_url).query).items()}
    assert qs["method"] == "alipay.trade.page.pay" and qs["app_id"] == "2021000001" and qs["sign_type"] == "RSA2"
    biz = json.loads(qs["biz_content"])
    assert biz["out_trade_no"] == "PF4" and biz["total_amount"] == "8.80"
    content = _alipay_sign_content(qs, exclude_sign_type=False)
    assert _rsa_verify_sha256(serialization.load_pem_public_key(merchant_pub.encode()), content, qs["sign"])
    with pytest.raises(PaymentGatewayError):
        gw.create_payment(order_no="PF4", amount_cents=100, subject="x", pay_method="wechat", notify_url="n", return_url="r")

    notify = {
        "app_id": "2021000001",
        "out_trade_no": "PF4",
        "trade_no": "ALI-TX-1",
        "total_amount": "8.80",
        "trade_status": "TRADE_SUCCESS",
        "sign_type": "RSA2",
    }
    from urllib.parse import urlencode

    def sign_notify(data: dict) -> bytes:
        d = dict(data)
        d["sign"] = _rsa_sign_sha256(serialization.load_pem_private_key(alipay_priv.encode(), password=None), _alipay_sign_content(d, exclude_sign_type=True))
        return urlencode(d).encode()

    n = gw.verify_notify(headers={}, body=sign_notify(notify))
    assert n.status == "success" and n.amount_cents == 880 and n.order_no == "PF4"
    # 使用原签名篡改金额 → 验签失败（金额一致性由业务层再次校验）
    tampered_body = sign_notify(notify).replace(b"total_amount=8.80", b"total_amount=8.79")
    with pytest.raises(PaymentGatewayError):
        gw.verify_notify(headers={}, body=tampered_body)
    ignored = dict(notify, trade_status="TRADE_CLOSED")
    n2 = gw.verify_notify(headers={}, body=sign_notify(ignored))
    assert n2.status == "ignored"
    wrong_app = dict(notify, app_id="other")
    with pytest.raises(PaymentGatewayError):
        gw.verify_notify(headers={}, body=sign_notify(wrong_app))
    with pytest.raises(PaymentGatewayError):
        gw.verify_notify(headers={}, body=b"no_sign=1")

    refund = gw.refund(order_no="PF4", amount_cents=880, total_amount_cents=880)
    assert refund["status"] == "succeeded" and refund["refundId"] == "ALIREF1"
    assert "alipay.trade.refund" in captured["body"]
    with pytest.raises(PaymentGatewayError):
        AlipayGateway(app_id="", private_key_pem=merchant_priv, alipay_public_key_pem=alipay_pub)


def test_build_payment_gateway_errors(monkeypatch):
    for var in ("PAPERFORGE_PAYMENT_GATEWAY", "PAPERFORGE_EPAY_PID", "PAPERFORGE_EPAY_KEY"):
        monkeypatch.delenv(var, raising=False)
    assert isinstance(build_payment_gateway("mock"), MockPaymentGateway)
    with pytest.raises(PaymentGatewayError):
        build_payment_gateway("epay")
    with pytest.raises(PaymentGatewayError):
        build_payment_gateway("unknown")


# ---------------------------------------------------------------------------
# PaperPass 适配层
# ---------------------------------------------------------------------------


def test_mock_paperpass_is_disclosed_and_bounded():
    prov = MockPaperPassProvider()
    text = "随着数字经济的快速发展，数字化转型已经成为推动高质量发展的重要引擎。组织需要通过数据要素、业务流程再造与技术融合，持续提升治理能力和服务效能。"
    rep = prov.run_check(text, "张三_论文.txt", 100)
    assert rep["providerMode"] == "mock"
    assert "演示模式" in rep["providerModeLabel"]
    assert "不代表 PaperPass 真实结果" in rep["note"]
    assert rep["similarity"] > 0
    assert rep["status"] == "completed" and rep["taskId"].startswith("mockpp-")
    # 不保留正文
    for t in prov._tasks.values():
        assert "text" not in t
    short = prov.run_check("短文本", "a.txt", 3)
    assert short["similarity"] == 0.0
    bal = prov.getBalance()
    assert bal["available"] is True and bal["mode"] == "mock"
    with pytest.raises(PaperPassError):
        prov.queryTask("not-exist")


def test_paperpass_client_poll_normalize_and_errors():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.headers.get("Authorization")))
        assert request.headers.get("Authorization") == "Bearer pp-token"
        if request.url.path == "/submit":
            body = json.loads(request.content)
            assert body["fileName"] == "masked.txt" and body["wordCount"] == 100
            return httpx.Response(200, json={"code": 0, "data": {"task_id": "UP-1"}})
        if request.url.path == "/query/UP-1":
            n = sum(1 for c in calls if c[1] == "/query/UP-1")
            if n == 1:
                return httpx.Response(200, json={"data": {"status": "processing", "progress": "40%"}})
            return httpx.Response(200, json={"data": {"status": "done", "progress": 100}})
        if request.url.path == "/report/UP-1":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "similarity": "18.5%",
                        "citation_rate": 0.052,
                        "matches": [
                            {"text": "数据要素能够降低交易成本并提升效率", "matched_text": "降低交易成本", "source_title": "某期刊", "url": "https://example.org/s", "matched_chars": 12},
                            {"content": "无关来源片段", "source": "第二来源"},
                            "字符串片段",
                        ],
                        "sources": [{"title": "某期刊", "rate": 0.12, "matched_chars": 20, "fragment_count": 1, "url": "https://example.org/s"}],
                    },
                },
            )
        if request.url.path == "/balance":
            return httpx.Response(200, json={"data": {"balance": "123.45", "currency": "CNY"}})
        return httpx.Response(404, json={})

    sleeps = []
    client = PaperPassClient(
        "https://pp.example.test",
        "pp-token",
        poll_interval=0.5,
        poll_timeout=10,
        transport=httpx.MockTransport(handler),
        sleep_fn=sleeps.append,
    )
    rep = client.run_check("论文正文内容", "masked.txt", 100)
    assert rep["providerMode"] == "http" and rep["provider"] == "paperpass"
    assert rep["upstreamTaskId"] == "UP-1"
    assert rep["similarity"] == 18.5 and rep["citationRate"] == 5.2
    assert len(rep["fragments"]) == 3
    f0 = rep["fragments"][0]
    assert f0["excerpt"][f0["matchStart"]:f0["matchEnd"]] == "降低交易成本"
    assert f0["sourceUrl"] == "https://example.org/s" and f0["matchedChars"] == 12
    assert rep["sources"][0]["title"] == "某期刊" and rep["sources"][0]["similarity"] == 12.0
    assert sleeps == [0.5]
    assert client.getBalance()["balance"] == 123.45
    assert calls[0][:2] == ("POST", "/submit")

    # 错误映射
    for status, contains in ((401, "凭证无效"), (429, "限流"), (500, "HTTP 500")):
        c = PaperPassClient("https://pp.example.test", "t", transport=httpx.MockTransport(lambda req, s=status: httpx.Response(s, json={"message": "x"})))
        with pytest.raises(PaperPassError) as ei:
            c.getBalance()
        assert contains in str(ei.value)
    c = PaperPassClient("https://pp.example.test", "t", transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"code": 4001, "message": "余额不足"})))
    with pytest.raises(PaperPassError) as ei:
        c.getBalance()
    assert "余额不足" in str(ei.value)
    c = PaperPassClient("https://pp.example.test", "t", transport=httpx.MockTransport(lambda req: httpx.Response(200, text="bad")))
    with pytest.raises(PaperPassError):
        c.getBalance()
    c = PaperPassClient("https://pp.example.test", "t", transport=httpx.MockTransport(lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("t"))))
    with pytest.raises(PaperPassError) as ei:
        c.getBalance()
    assert "超时" in str(ei.value)

    # 状态失败
    def failed_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/submit":
            return httpx.Response(200, json={"data": {"taskId": "F1"}})
        return httpx.Response(200, json={"data": {"status": "failed", "error": "文本无法解析"}})

    cf = PaperPassClient("https://pp.example.test", "t", transport=httpx.MockTransport(failed_handler), sleep_fn=lambda x: None)
    with pytest.raises(PaperPassError) as ei:
        cf.run_check("正文", "a.txt", 10)
    assert "文本无法解析" in str(ei.value)

    # 轮询超时（用真实短超时，仅 0.05s）
    def slow_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/submit":
            return httpx.Response(200, json={"data": {"taskId": "S1"}})
        return httpx.Response(200, json={"data": {"status": "pending"}})

    cs = PaperPassClient("https://pp.example.test", "t", transport=httpx.MockTransport(slow_handler), poll_timeout=0.05, poll_interval=0.01)
    with pytest.raises(PaperPassError) as ei:
        cs.run_check("正文", "a.txt", 10)
    assert "超时" in str(ei.value)

    with pytest.raises(PaperPassError):
        PaperPassClient("ftp://bad", "t")
    with pytest.raises(PaperPassError):
        PaperPassClient("https://pp.example.test", "")


def test_paperpass_normalize_report_variants_and_factory(monkeypatch):
    c = PaperPassClient("https://pp.example.test", "t", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    norm = c.normalize_report(
        {
            "report": {
                "total_similarity": 0.256,
                "quote_rate": "3.5%",
                "similar_list": [{"excerpt": "ABCDEFG", "highlight": "CDE", "source": "S", "source_url": "javascript:alert(1)"}],
            }
        },
        "T9",
    )
    assert norm["similarity"] == 25.6 and norm["citationRate"] == 3.5
    frag = norm["fragments"][0]
    assert frag["excerpt"][frag["matchStart"]:frag["matchEnd"]] == "CDE"
    assert "sourceUrl" not in frag  # 非 http(s) 链接被丢弃
    assert norm["sources"][0]["title"] == "S"
    # 百分比边界
    n2 = c.normalize_report({"similarity": 1.0, "citation_rate": 0, "matches": []}, "T10")
    assert n2["similarity"] == 100.0 and n2["citationRate"] == 0.0

    assert isinstance(build_paperpass_provider("mock"), MockPaperPassProvider)
    p = build_paperpass_provider("http", api_url="https://pp.example.test", api_token="tok", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    assert isinstance(p, PaperPassClient)
    with pytest.raises(PaperPassError):
        build_paperpass_provider("http", api_url="https://pp.example.test", api_token="")
    with pytest.raises(PaperPassError):
        build_paperpass_provider("weird")
    assert_no_cnki("PaperPass 官方")
    with pytest.raises(PaperPassError):
        assert_no_cnki("知网 API")
    with pytest.raises(PaperPassError):
        assert_no_cnki("CNKI proxy")
    monkeypatch.delenv("PAPERFORGE_PAPERPASS_MODE", raising=False)
    assert isinstance(build_paperpass_provider(), MockPaperPassProvider)