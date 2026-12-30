from __future__ import annotations

import io
import json
from urllib.parse import unquote

from docx import Document

from paperforge.platform.database import Order
from helpers import FakeAcademic, FakePaperPass, api_client, login, register, run_async


REWRITE_TEXT = (
    "综上所述，数据要素显著提升县域电商效率，因此具有非常重要的现实意义。"
    "研究结果表明，平台经济发展能够有效降低交易成本并优化资源配置。"
    "2024年样本企业营收增长12.5%，引用文献[1]也支持这一结论。"
)


def make_docx_bytes(paragraphs: list[str]) -> bytes:
    doc = Document()
    doc.add_heading("摘要", level=1)
    for p in paragraphs:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_public_pricing_pay_redirects_and_pricing_guard(bundles):
    b = bundles(subdir="pricing", paperpass_override=FakePaperPass(), academic_override=FakeAcademic())

    async def scenario():
        async with api_client(b.app) as client:
            r = await client.get("/api/pricing")
            assert r.status_code == 200
            pricing = r.json()
            items = {i["key"]: i for i in pricing["items"]}
            assert set(items) == {"paperpass", "academic", "private", "aigc", "rewrite"}
            assert items["paperpass"]["unitPriceCents"] >= 140
            assert items["private"]["unit"] == "per_document"
            assert pricing["comboMinItems"] == 3 and pricing["comboDiscountPercent"] == 10
            assert pricing["classPackageCredits"] == 50 and pricing["currency"] == "CNY"
            # 公开价目不得泄露后台字段
            assert "paperpass_floor_cents" not in json.dumps(pricing)
            assert "display" not in pricing

            ah = await login(client, "admin@test.local", "Admin@123456")
            r = await client.get("/api/admin/pricing", headers=ah)
            assert r.status_code == 200
            full = r.json()
            assert full["priceFloorSatisfied"] is True
            assert full["display"]["paperpassFloorYuan"] == "1.40"
            original = {k: full[k] for k in (
                "paperpass_per_1000_cents", "paperpass_floor_cents", "academic_per_1000_cents",
                "private_per_item_cents", "aigc_per_1000_cents", "rewrite_per_1000_cents",
                "combo_discount_percent", "class_package_price_cents",
            )}

            # 低于限价被拒
            r = await client.put("/api/admin/pricing", headers=ah, json={"paperpass_per_1000_cents": 139, "paperpass_floor_cents": 140})
            assert r.status_code == 422 and r.json()["code"] == "below_price_floor"
            r = await client.put("/api/admin/pricing", headers=ah, json={"paperpass_floor_cents": 0})
            assert r.status_code == 400
            r = await client.put("/api/admin/pricing", headers=ah, json={"combo_discount_percent": 51})
            assert r.status_code == 400
            r = await client.put("/api/admin/pricing", headers=ah, json={"private_per_item_cents": -1})
            assert r.status_code == 400
            # 普通用户不可改价
            h = await register(client)
            r = await client.put("/api/admin/pricing", headers=h, json=original)
            assert r.status_code == 403

            # 调整价格 → 公开价目与订单报价同步（含组合折扣四舍五入分摊）
            newp = dict(original)
            newp.update({"paperpass_per_1000_cents": 200, "paperpass_floor_cents": 140, "academic_per_1000_cents": 100, "aigc_per_1000_cents": 50, "combo_discount_percent": 20})
            r = await client.put("/api/admin/pricing", headers=ah, json=newp)
            assert r.status_code == 200, r.text
            assert r.json()["display"]["paperpassPer1000Yuan"] == "2.00"
            r = await client.get("/api/pricing")
            pmap = {i["key"]: i for i in r.json()["items"]}
            assert pmap["paperpass"]["unitPriceCents"] == 200 and r.json()["comboDiscountPercent"] == 20

            # 上传 4 项检测，验证报价合计 = 组合折后总价
            from test_platform_flow import upload_check
            r = await upload_check(client, h, check_types="paperpass,academic,private,aigc")
            assert r.status_code == 201, r.text
            up = r.json()
            q = up["quote"]
            assert q["discountPercent"] == 20
            assert sum(i["amountCents"] for i in q["items"]) == q["totalCents"] == up["estimatedPriceCents"]
            assert q["subtotalCents"] - q["discountCents"] == q["totalCents"]
            ono = up["orderNo"]

            # 支付入口 /pay/wechat/{no}、/pay/alipay/{no} 302 到工作台支付页
            r = await client.get(f"/pay/wechat/{ono}", follow_redirects=False)
            assert r.status_code == 302 and r.headers["location"].endswith(f"/#/pay/{ono}")
            r = await client.get(f"/pay/alipay/{ono}", follow_redirects=False)
            assert r.status_code == 302 and r.headers["location"].endswith(f"/#/pay/{ono}")

            # 发起支付后 meta 持久化 payUrl / qrText / payMethod，刷新页面仍可继续
            r = await client.post(f"/api/orders/{ono}/pay", headers=h, json={"payMethod": "alipay"})
            assert r.status_code == 200, r.text
            pay = r.json()
            assert pay["payMethod"] == "alipay" and pay["mock"] is True
            r = await client.get(f"/api/orders/{ono}", headers=h)
            meta = r.json()["order"]["meta"]
            assert meta["payUrl"] == pay["payUrl"] and meta["payMethod"] == "alipay" and "qrText" in meta
            # 不泄露给其他用户
            h2 = await register(client, "u2@test.local")
            r = await client.get(f"/api/orders/{ono}", headers=h2)
            assert r.status_code == 404

            # 恢复默认价格，避免影响其它场景
            r = await client.put("/api/admin/pricing", headers=ah, json=original)
            assert r.status_code == 200

    run_async(scenario())


def test_rewrite_docx_payment_flow_header_and_mismatch(bundles):
    b = bundles(subdir="rw_docx", paperpass_override=FakePaperPass(), academic_override=FakeAcademic())
    docx_bytes = make_docx_bytes([REWRITE_TEXT, "第二段用于验证数字 2025 与引用[2]保持不变。"])

    async def scenario():
        async with api_client(b.app) as client:
            h = await register(client)
            # 未支付首次请求 → 402 payment_required（同时返回订单号与报价）
            r = await client.post(
                "/api/rewrite/docx",
                headers=h,
                data={"mode": "deep"},
                files={"file": ("我的论文_张三.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 402, r.text
            body = r.json()
            assert body["code"] == "payment_required" and body["orderNo"] and body["amountCents"] > 0
            assert body["requiresPayment"] is True
            ono = body["orderNo"]
            assert "张三" not in body["detail"]

            # 订单用途为 rewrite，包含文档改写说明
            r = await client.get(f"/api/orders/{ono}", headers=h)
            assert r.status_code == 200
            order = r.json()["order"]
            assert order["purpose"] == "rewrite" and order["status"] == "pending"

            # 支付
            r = await client.post(f"/api/orders/{ono}/pay", headers=h, json={"payMethod": "wechat"})
            assert r.status_code == 200
            r = await client.post(f"/api/orders/{ono}/mock-pay", headers=h)
            assert r.status_code == 200 and r.json()["newlyPaid"] is True

            # 内容不一致 → 400 rewrite_mismatch，订单不被消费
            other_bytes = make_docx_bytes(["这是一段完全不同的内容，用于校验订单与文本绑定。"])
            r = await client.post(
                "/api/rewrite/docx", headers=h, data={"mode": "deep", "orderNo": ono},
                files={"file": ("改后.docx", other_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 400 and r.json()["code"] == "rewrite_mismatch"
            # 模式不一致 → 同样拒绝且订单仍可用
            r = await client.post(
                "/api/rewrite/docx", headers=h, data={"mode": "light", "orderNo": ono},
                files={"file": ("我的论文.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 400 and r.json()["code"] == "rewrite_mismatch"
            r = await client.get(f"/api/orders/{ono}", headers=h)
            assert r.json()["order"]["status"] == "paid" and r.json()["order"]["consumedAt"] is None

            # 正常改写：返回 docx + X-PaperForge-Rewrite-Report 头（URL 编码 JSON）
            r = await client.post(
                "/api/rewrite/docx", headers=h, data={"mode": "deep", "orderNo": ono},
                files={"file": ("我的论文_张三.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 200, r.text
            assert "wordprocessingml" in r.headers["content-type"]
            assert "attachment" in r.headers["content-disposition"]
            assert "paperforge-rewritten" in r.headers["content-disposition"]
            assert "张三" not in r.headers["content-disposition"]
            hdr = r.headers.get("x-paperforge-rewrite-report")
            assert hdr and len(hdr) < 7000
            report = json.loads(unquote(hdr))
            assert report["mode"] == "deep" and report["orderNo"] == ono
            assert report["chargedCents"] == body["amountCents"]
            assert report["changed"] is True and report["changesCount"] >= 1
            assert "disclaimers" in report
            # 输出 docx 可被 python-docx 重新打开，且数字/引用保持不变
            out = Document(io.BytesIO(r.content))
            out_text = "\n".join(p.text for p in out.paragraphs)
            assert "2024" in out_text and "12.5%" in out_text and "[1]" in out_text
            assert "2025" in out_text and "[2]" in out_text
            assert out.paragraphs[0].text == "摘要"

            # 订单已被消费：再次使用 → 409 order_consumed
            r = await client.post(
                "/api/rewrite/docx", headers=h, data={"mode": "deep", "orderNo": ono},
                files={"file": ("我的论文_张三.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 409 and r.json()["code"] == "order_consumed"
            # 其他用户不可用该订单（不泄露订单存在性）
            h2 = await register(client, "u2@test.local")
            r = await client.post(
                "/api/rewrite/docx", headers=h2, data={"mode": "deep", "orderNo": ono},
                files={"file": ("我的论文_张三.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 404

            # 格式与空文件校验
            r = await client.post("/api/rewrite/docx", headers=h, data={"mode": "deep"}, files={"file": ("a.txt", b"hello", "text/plain")})
            assert r.status_code == 400 and r.json()["code"] == "invalid_file_type"
            r = await client.post("/api/rewrite/docx", headers=h, data={"mode": "extreme"},
                                  files={"file": ("a.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
            assert r.status_code == 400 and r.json()["code"] == "invalid_mode"
            r = await client.post("/api/rewrite/docx", headers=h, data={"mode": "deep"}, files={"file": ("bad.docx", b"not-a-zip", "application/octet-stream")})
            assert r.status_code == 400 and r.json()["code"] == "document_parse_error"

    run_async(scenario())


def test_rewrite_text_failure_does_not_consume_paid_order(bundles):
    """改写执行失败不应消耗已支付订单（订单仍可在修正后重试）。"""
    from paperforge import rewrite as rw_mod
    from paperforge.platform import app as app_mod

    b = bundles(subdir="rw_fail", paperpass_override=FakePaperPass(), academic_override=FakeAcademic())
    text = "综上所述，数据要素显著提升县域电商效率，因此具有非常重要的现实意义。2024年增长12.5%[1]。"

    async def scenario():
        async with api_client(b.app) as client:
            h = await register(client)
            r = await client.post("/api/rewrite", headers=h, json={"text": text, "mode": "deep"})
            assert r.status_code == 402
            ono = r.json()["orderNo"]
            r = await client.post(f"/api/orders/{ono}/pay", headers=h, json={"payMethod": "wechat"})
            assert r.status_code == 200
            r = await client.post(f"/api/orders/{ono}/mock-pay", headers=h)
            assert r.status_code == 200

            original = app_mod._execute_rewrite_text

            def broken(state, user, raw_text, mode, order_no):
                raise app_mod.ServiceError("改写引擎暂不可用", 502, "rewrite_engine_error")

            # 直接验证 _execute_rewrite_text 抛错时未消费订单：借助端点调用时替换引用
            import paperforge.platform.app as real_app
            real_app._execute_rewrite_text = broken
            try:
                r = await client.post("/api/rewrite", headers=h, json={"text": text, "mode": "deep", "orderNo": ono})
                assert r.status_code == 502 and r.json()["code"] == "rewrite_engine_error"
            finally:
                real_app._execute_rewrite_text = original

            # 订单仍为已支付、未消费，可再次成功使用
            with b.app.state.pf.db.session() as db:
                order = db.get(Order, ono)
                assert order.status == "paid" and order.consumed_at is None
            r = await client.post("/api/rewrite", headers=h, json={"text": text, "mode": "deep", "orderNo": ono})
            assert r.status_code == 200, r.text
            assert r.json()["chargedCents"] > 0

    run_async(scenario())


def test_cors_exposes_download_and_report_headers(bundles):
    b = bundles(subdir="cors")

    async def scenario():
        async with api_client(b.app) as client:
            r = await client.get("/api/health", headers={"Origin": "https://web.example"})
            assert r.status_code == 200
            assert "access-control-allow-origin" in r.headers
            expose = (r.headers.get("access-control-expose-headers") or "").lower()
            assert "content-disposition" in expose
            assert "x-paperforge-report" in expose
            assert "x-paperforge-rewrite-report" in expose

            # 静态工作台入口可访问（自托管 SPA 所需资源均在 /assets 下）
            r = await client.get("/")
            assert r.status_code == 200 and "text/html" in r.headers["content-type"]
            assert "/assets/js/app.js" in r.text
            r = await client.get("/privacy")
            assert r.status_code == 200 and "PaperForge" in r.text
            for asset in ("/assets/js/app.js", "/assets/js/pages/admin.js", "/assets/js/ui.js", "/assets/js/pages/privacy.js", "/assets/styles.css"):
                r = await client.get(asset)
                assert r.status_code == 200, asset
            # 关键静态资源声明/实现存在
            r = await client.get("/assets/js/pages/admin.js")
            assert "renderAdmin" in r.text
            r = await client.get("/assets/js/ui.js")
            assert "confirmDialog" in r.text and "confirmText" in r.text

    run_async(scenario())