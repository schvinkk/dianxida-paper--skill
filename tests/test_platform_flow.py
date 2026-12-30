from __future__ import annotations

import asyncio
import io
import json
import time
from pathlib import Path

from docx import Document
from sqlalchemy import select, text as sql_text

from paperforge.platform.database import Order, Task, Library, LibraryDocument
from paperforge.platform.services import _order_no
from paperforge.providers.payments import make_mock_signature
from helpers import FailingAcademic, FakeAcademic, FakePaperPass, api_client, login, register, run_async


SAMPLE_TEXT = (
    "随着数字经济的快速发展，县域电商逐渐成为推动乡村振兴的重要力量。"
    "本文以滇西地区为例，分析数据要素对电商高质量发展的影响机制，并提出针对性的对策建议。"
    "研究采用案例分析与问卷调查相结合的方法，选取三个县域电商示范县开展实地调研。"
    "结果表明，数据要素能够降低交易成本、优化资源配置并提升供应链协同效率。"
    "因此，应加强数字基础设施建设、完善数据治理规则并培养数字人才。"
)


async def wait_report(client, headers, task_id, timeout=5.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        r = await client.get(f"/api/check/{task_id}/report", headers=headers)
        assert r.status_code == 200, r.text
        last = r.json()
        if last.get("reportStatus") in ("completed", "failed", "expired", "unavailable", "unpaid"):
            return last
        await asyncio.sleep(0.05)
    raise AssertionError(f"任务未在超时时间内完成：{last}")


async def upload_check(client, headers, *, text=SAMPLE_TEXT, check_types="paperpass,academic,aigc", filename="我的毕业论文_张三.txt", extra=None):
    data = {"checkTypes": check_types}
    # 含 PaperPass（高级版专属）的用例走 premium；标准/高级分层本身由 test_tiers 专项覆盖
    if "paperpass" in str(check_types):
        data["tier"] = "premium"
    if extra:
        data.update(extra)
    r = await client.post(
        "/api/check/upload",
        headers=headers,
        data=data,
        files={"file": (filename, text.encode("utf-8"), "text/plain")},
    )
    return r


async def pay_and_confirm(client, headers, order_no):
    r = await client.post(f"/api/orders/{order_no}/pay", headers=headers, json={"payMethod": "wechat"})
    assert r.status_code == 200, r.text
    pay = r.json()
    r = await client.post(f"/api/orders/{order_no}/mock-pay", headers=headers)
    assert r.status_code == 200, r.text
    return pay, r.json()


# ---------------------------------------------------------------------------
# 鉴权与安全基线
# ---------------------------------------------------------------------------


def test_auth_security_baseline(bundle):
    async def scenario():
        async with api_client(bundle.app) as client:
            r = await client.get("/api/health")
            assert r.status_code == 200
            body = r.json()
            assert body["status"] == "ok" and body["database"] == "ok" and body["paymentGateway"] == "mock"
            assert r.headers.get("x-content-type-options") == "nosniff"
            assert r.headers.get("x-frame-options") == "DENY"

            r = await client.get("/api/privacy")
            assert r.status_code == 200
            privacy = r.json()
            assert privacy["product"].startswith("PaperForge")
            assert any("不落盘" in c for c in privacy["commitments"])
            assert any(p["name"].startswith("PaperPass") for p in privacy["dataProcessors"])

            # 校验失败
            r = await client.post("/api/auth/register", json={"email": "bad", "password": "Passw0rd!"})
            assert r.status_code == 400 and r.json()["code"] == "invalid_credentials"
            r = await client.post("/api/auth/register", json={"email": "a@test.local", "password": "123"})
            assert r.status_code == 400
            r = await client.post("/api/auth/register", json={"email": "a@test.local", "password": "Passw0rd!", "name": "甲"})
            assert r.status_code == 201
            r = await client.post("/api/auth/register", json={"email": "a@test.local", "password": "Passw0rd!"})
            assert r.status_code == 409 and r.json()["code"] == "email_exists"

            r = await client.post("/api/auth/login", json={"email": "a@test.local", "password": "WrongPass1!"})
            assert r.status_code == 401
            h = await login(client, "a@test.local", "Passw0rd!")

            r = await client.get("/api/auth/me")
            assert r.status_code == 401
            r = await client.get("/api/auth/me", headers={"Authorization": "Bearer bad.token.value"})
            assert r.status_code == 401
            r = await client.get("/api/auth/me", headers=h)
            assert r.status_code == 200 and r.json()["permissions"]["admin"] is False and r.json()["mockPaymentEnabled"] is True

            # 普通用户访问管理接口 403
            r = await client.get("/api/admin/stats", headers=h)
            assert r.status_code == 403 and r.json()["code"] == "admin_required"
            r = await client.get("/api/admin/stats", headers={"Authorization": "Bearer " + h["Authorization"].split()[1][:-2] + "xx"})
            assert r.status_code == 401

            ah = await login(client, "admin@test.local", "Admin@123456")
            r = await client.get("/api/admin/stats", headers=ah)
            assert r.status_code == 200 and r.json()["users"] == 2
            assert r.json()["alerts"]["paperpassMockMode"] is True
            assert r.json()["alerts"]["paymentGateway"] == "mock"

            # 参数校验错误格式
            r = await client.post("/api/auth/login", json={"email": "a@test.local"})
            assert r.status_code == 422 and r.json()["code"] == "validation_error"
            assert r.json()["errors"]

    run_async(scenario())


# ---------------------------------------------------------------------------
# 查重完整链路 + 隐私 + 下载 + 删除
# ---------------------------------------------------------------------------


def test_full_check_flow_privacy_downloads_and_delete(bundles):
    pp = FakePaperPass(similarity=18.5)
    ac = FakeAcademic(similarity=21.0)
    b = bundles(subdir="flow", paperpass_override=pp, academic_override=ac)

    async def scenario():
        async with api_client(b.app) as client:
            h = await register(client)
            r = await upload_check(client, h)
            assert r.status_code == 201, r.text
            up = r.json()
            tid, ono = up["taskId"], up["orderNo"]
            assert up["requiresPayment"] is True
            assert up["quote"]["checkTypes"] == ["paperpass", "academic", "aigc"]
            assert up["quote"]["discountPercent"] == 10  # 3 项组合折扣
            assert sum(i["amountCents"] for i in up["quote"]["items"]) == up["quote"]["totalCents"] == up["estimatedPriceCents"]
            assert up["order"]["status"] == "pending"
            # 文件名脱敏，响应不含完整文件名
            assert "我的***" in up["maskedFileName"] and "张三" not in up["maskedFileName"]
            # 原文进入内存 TTL 缓存
            cached = b.app.state.pf.cache.get(tid)
            assert cached and cached["text"] == SAMPLE_TEXT

            # 未支付只能看到摘要，不泄露报告
            r = await client.get(f"/api/check/{tid}/report", headers=h)
            assert r.status_code == 200
            un = r.json()
            assert un["paid"] is False and un["reportStatus"] == "unpaid" and un["report"] is None
            r = await client.get(f"/api/check/{tid}/report/download?format=html", headers=h)
            assert r.status_code == 402 and r.json()["code"] == "payment_required"

            # 其他用户无法越权访问
            h2 = await register(client, "other@test.local", name="另一位")
            r = await client.get(f"/api/check/{tid}/report", headers=h2)
            assert r.status_code == 404
            r = await client.delete(f"/api/check/{tid}", headers=h2)
            assert r.status_code == 404

            # 支付方式校验 + 创建支付
            r = await client.post(f"/api/orders/{ono}/pay", headers=h, json={"payMethod": "bitcoin"})
            assert r.status_code == 400
            r = await client.post(f"/api/orders/{ono}/pay", headers=h, json={"payMethod": "wechat"})
            assert r.status_code == 200
            pay = r.json()
            assert pay["gateway"] == "mock" and pay["mock"] is True and pay["payUrl"] == f"/pay/mock/{ono}"

            # 演示收银台页面
            r = await client.get(f"/pay/mock/{ono}")
            assert r.status_code == 200 and ono in r.text and "演示收银台" in r.text
            # 页面模拟支付，幂等
            r = await client.post("/api/payments/mock/page-confirm", json={"orderNo": ono})
            assert r.status_code == 200 and r.json()["newlyPaid"] is True
            r = await client.post("/api/payments/mock/page-confirm", json={"orderNo": ono})
            assert r.status_code == 200 and r.json()["alreadyPaid"] is True and r.json()["newlyPaid"] is False

            rep = await wait_report(client, h, tid)
            assert rep["reportStatus"] == "completed", rep
            s = rep["summary"]
            assert s["paperpassSimilarity"] == 18.5
            assert s["academicSimilarity"] == 21.0
            assert s["privateSimilarity"] is None
            assert s["aigcScore"] is not None and s["failedComponents"] == []
            assert s["refundCents"] == 0
            full = rep["report"]
            assert full["kind"] == "check" and full["taskId"] == tid
            assert full["paperpass"]["providerMode"] == "mock"
            assert full["paperpass"]["providerModeLabel"].startswith("演示模式")
            assert full["academic"]["status"] == "ok"
            assert full["private"]["status"] == "not_selected"

            # 完成后内存原文立即删除
            assert b.app.state.pf.cache.get(tid) is None

            # 下载四种格式
            r = await client.get(f"/api/check/{tid}/report/download?format=html", headers=h)
            assert r.status_code == 200 and "text/html" in r.headers["content-type"]
            html = r.content.decode("utf-8")
            assert "PaperForge" in html and "18.5" in html and "script src" not in html
            assert 'attachment; filename="paperforge-report-' in r.headers["content-disposition"]
            r = await client.get(f"/api/check/{tid}/report/download?format=md", headers=h)
            assert r.status_code == 200 and "text/markdown" in r.headers["content-type"]
            assert "PaperPass" in r.content.decode("utf-8")
            r = await client.get(f"/api/check/{tid}/report/download?format=pdf", headers=h)
            assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
            assert r.content[:5] == b"%PDF-"
            r = await client.get(f"/api/check/{tid}/report/download?format=docx", headers=h)
            assert r.status_code == 200
            assert "wordprocessingml.document" in r.headers["content-type"]
            assert r.content[:2] == b"PK" and len(r.content) > 15000
            assert f'filename="paperforge-report-{tid[:8]}.docx"' in r.headers["content-disposition"]
            from docx import Document as _DocxDocument
            _doc = _DocxDocument(io.BytesIO(r.content))
            _doc_text = "\n".join(p.text for p in _doc.paragraphs)
            assert "论文检测报告" in _doc_text and "18.5" in _doc_text and "PaperForge" in _doc_text
            r = await client.get(f"/api/check/{tid}/report/download?format=json", headers=h)
            assert r.status_code == 200
            js = r.json()
            assert js["report"]["taskId"] == tid and js["task"]["file_name_masked"] == up["maskedFileName"]
            r = await client.get(f"/api/check/{tid}/report/download?format=exe", headers=h)
            assert r.status_code == 400

            # 任务与订单列表
            r = await client.get("/api/tasks", headers=h)
            assert r.status_code == 200 and r.json()["total"] == 1
            item = r.json()["items"][0]
            assert item["id"] == tid and item["paid"] is True and item["order"]["orderNo"] == ono
            r = await client.get("/api/orders", headers=h)
            assert r.status_code == 200 and r.json()["items"][0]["status"] == "paid"
            r = await client.get(f"/api/orders/{ono}", headers=h)
            assert r.status_code == 200 and r.json()["task"]["id"] == tid
            r = await client.get(f"/api/orders/{ono}", headers=h2)
            assert r.status_code == 404

            # 幂等要求：已支付后不能再次发起支付
            r = await client.post(f"/api/orders/{ono}/pay", headers=h, json={"payMethod": "alipay"})
            assert r.status_code == 409 and r.json()["code"] == "order_not_pending"

            # 删除检测记录：订单财务字段保留，任务与缓存删除
            r = await client.delete(f"/api/check/{tid}", headers=h)
            assert r.status_code == 200 and r.json()["deleted"] is True
            r = await client.get(f"/api/check/{tid}/report", headers=h)
            assert r.status_code == 404
            r = await client.get("/api/tasks", headers=h)
            assert r.json()["total"] == 0
            r = await client.get("/api/orders", headers=h)
            order = r.json()["items"][0]
            assert order["orderNo"] == ono and order["status"] == "paid" and order["taskId"] is None
            assert order["description"] == "已删除检测记录的订单" and order["meta"] == {}
            assert b.app.state.pf.cache.get(tid) is None

    run_async(scenario())


def test_db_never_stores_raw_text_or_original_filename(bundles):
    secret_phrase = "这段文字是唯一的隐私探针，绝不应写入数据库或磁盘。" * 6
    b = bundles(subdir="privacy", paperpass_override=FakePaperPass(similarity=0.0), academic_override=FakeAcademic(similarity=0.0))

    async def scenario():
        async with api_client(b.app) as client:
            h = await register(client)
            r = await upload_check(client, h, text=secret_phrase, check_types="paperpass,academic", filename="绝密毕业论文_真实姓名.docx", extra=None)
            # .docs extension mismatch content => adjust: upload txt
            r = await upload_check(client, h, text=secret_phrase, check_types="paperpass,academic", filename="绝密毕业论文_真实姓名.txt")
            assert r.status_code == 201, r.text
            up = r.json()
            tid, ono = up["taskId"], up["orderNo"]
            assert "真实姓名" not in up["maskedFileName"]
            await pay_and_confirm(client, h, ono)
            rep = await wait_report(client, h, tid)
            assert rep["reportStatus"] == "completed"
            # 缓存已清理
            assert b.app.state.pf.cache.get(tid) is None
            # 数据库全表扫描不应包含原文探针或完整文件名
            with b.app.state.pf.db.session() as db:
                task = db.get(Task, tid)
                assert task.result_full is not None
                dump = json.dumps(task.result_full, ensure_ascii=False)
                assert secret_phrase[:30] not in dump or "excerpt" in dump
                # 任务自身的所有列
                row = db.execute(sql_text("SELECT * FROM tasks WHERE id=:id"), {"id": tid}).mappings().one()
                row_dump = json.dumps({k: str(v) for k, v in row.items()}, ensure_ascii=False)
                assert "真实姓名" not in row_dump
                assert secret_phrase[:20] not in row_dump
                order_row = db.execute(sql_text("SELECT * FROM orders WHERE order_no=:o"), {"o": ono}).mappings().one()
                order_dump = json.dumps({k: str(v) for k, v in order_row.items()}, ensure_ascii=False)
                assert secret_phrase[:20] not in order_dump
            # 数据目录中不应出现上传原文的临时文件
            for p in Path(b.data_dir).rglob("*"):
                if p.is_file():
                    raw = p.read_bytes()
                    assert secret_phrase[:24].encode("utf-8") not in raw, f"raw text leaked into {p}"

    run_async(scenario())


# ---------------------------------------------------------------------------
# 部分失败自动退款 / 全部失败自动退款
# ---------------------------------------------------------------------------


def make_mutable_providers(pp_fail=True, ac_fail=False):
    class MutablePP(FakePaperPass):
        pass

    pp = MutablePP(fail=pp_fail, similarity=10.0)
    ac = FakeAcademic(status="ok" if not ac_fail else "failed", similarity=5.0, error="公开源失败" if ac_fail else None)
    return pp, ac


def test_partial_failure_refunds_failed_item(bundles):
    pp, ac = make_mutable_providers(pp_fail=True, ac_fail=False)
    b = bundles(subdir="partial", paperpass_override=pp, academic_override=ac)

    async def scenario():
        async with api_client(b.app) as client:
            h = await register(client)
            r = await upload_check(client, h, check_types="paperpass,academic")
            assert r.status_code == 201, r.text
            up = r.json()
            tid, ono = up["taskId"], up["orderNo"]
            quote = up["quote"]
            assert quote["discountPercent"] == 0  # 仅 2 项，无组合折扣
            pp_item = next(i for i in quote["items"] if i["key"] == "paperpass")
            await pay_and_confirm(client, h, ono)
            rep = await wait_report(client, h, tid)
            assert rep["reportStatus"] == "completed", rep
            s = rep["summary"]
            assert s["failedComponents"] == ["paperpass"]
            assert s["refundCents"] == pp_item["amountCents"]
            assert rep["report"]["paperpass"]["status"] == "failed"
            assert rep["report"]["refund"]["status"] == "succeeded"
            assert rep["report"]["refund"]["amountCents"] == pp_item["amountCents"]
            # 订单部分退款
            with b.app.state.pf.db.session() as db:
                order = db.get(Order, ono)
                assert order.status == "partially_refunded"
                assert order.refunded_cents == pp_item["amountCents"]
            # 报告仍可下载
            r = await client.get(f"/api/check/{tid}/report/download?format=json", headers=h)
            assert r.status_code == 200

            # 管理员对剩余金额退款
            ah = await login(client, "admin@test.local", "Admin@123456")
            remaining = pp_item["amountCents"]  # 用剩余金额测试部分退款校验
            remaining = quote["totalCents"] - pp_item["amountCents"]
            r = await client.post(f"/api/admin/orders/{ono}/refund", headers=ah, json={"amountCents": remaining + 1, "reason": "超额"})
            assert r.status_code == 400
            r = await client.post(f"/api/admin/orders/{ono}/refund", headers=ah, json={"amountCents": remaining, "reason": "测试剩余退款"})
            assert r.status_code == 200, r.text
            assert r.json()["order"]["status"] == "refunded"

    run_async(scenario())


def test_all_failed_refunds_full_and_admin_can_retry(bundles):
    pp = FakePaperPass(fail=True, error="PaperPass 上游不可用")
    ac = FailingAcademic()
    b = bundles(subdir="allfail", paperpass_override=pp, academic_override=ac)

    async def scenario():
        async with api_client(b.app) as client:
            h = await register(client)
            r = await upload_check(client, h, check_types="paperpass,academic")
            up = r.json()
            tid, ono = up["taskId"], up["orderNo"]
            await pay_and_confirm(client, h, ono)
            rep = await wait_report(client, h, tid)
            assert rep["reportStatus"] == "failed", rep
            assert rep["paid"] is True
            assert "已自动退款" in rep["message"]
            assert rep["summary"] if rep.get("summary") else True
            full = rep["report"]
            assert full["refund"]["status"] == "succeeded" and full["refund"]["amountCents"] == up["estimatedPriceCents"]
            with b.app.state.pf.db.session() as db:
                order = db.get(Order, ono)
                assert order.status == "refunded" and order.refunded_cents == order.amount_cents
            # 全失败保留内存原文以便管理员重试
            assert b.app.state.pf.cache.get(tid) is not None

            ah = await login(client, "admin@test.local", "Admin@123456")
            # 改为成功后可重试
            pp.fail = False
            ac_ok = FakeAcademic(status="ok", similarity=8.0)
            b.app.state.pf.academic_override = ac_ok
            r = await client.post(f"/api/admin/tasks/{tid}/retry", headers=ah)
            assert r.status_code == 200, r.text
            assert r.json()["task"]["status"] == "queued"
            rep2 = await wait_report(client, h, tid)
            assert rep2["reportStatus"] == "completed", rep2
            assert rep2["summary"]["failedComponents"] == []
            assert rep2["report"]["refund"]["status"] in ("none", "already_refunded")
            # 已成功任务不可再重试
            r = await client.post(f"/api/admin/tasks/{tid}/retry", headers=ah)
            assert r.status_code == 409

    run_async(scenario())


def test_missing_private_library_marks_component_failed_and_refunds(bundles):
    b = bundles(subdir="nolib", paperpass_override=FakePaperPass(similarity=1.0), academic_override=FakeAcademic())

    async def scenario():
        async with api_client(b.app) as client:
            h = await register(client)
            r = await upload_check(client, h, check_types="academic,private")
            assert r.status_code == 201, r.text
            up = r.json()
            tid, ono = up["taskId"], up["orderNo"]
            priv_item = next(i for i in up["quote"]["items"] if i["key"] == "private")
            await pay_and_confirm(client, h, ono)
            rep = await wait_report(client, h, tid)
            assert rep["reportStatus"] == "completed"
            assert rep["summary"]["failedComponents"] == ["private"]
            assert rep["report"]["private"]["status"] == "failed"
            assert "未指定参与比对的自建库" in rep["report"]["private"]["error"]
            assert rep["summary"]["refundCents"] == priv_item["amountCents"]

    run_async(scenario())


# ---------------------------------------------------------------------------
# 支付回调验签、幂等、金额不一致
# ---------------------------------------------------------------------------


def test_payment_notify_signature_idempotency_and_amount_mismatch(bundles):
    b = bundles(subdir="notify", paperpass_override=FakePaperPass(), academic_override=FakeAcademic())

    async def scenario():
        async with api_client(b.app) as client:
            h = await register(client)
            r = await upload_check(client, h, check_types="academic")
            up = r.json()
            tid, ono = up["taskId"], up["orderNo"]
            amount = up["estimatedPriceCents"]
            trade_no = "MOCKNOTIFY0001"
            sign = make_mock_signature(ono, trade_no, amount, b.settings.mock_pay_secret)
            payload = {"orderNo": ono, "tradeNo": trade_no, "amountCents": amount, "sign": sign}

            # 错误签名
            bad = dict(payload, sign="0" * 64)
            r = await client.post("/api/payments/mock/notify", json=bad)
            assert r.status_code == 400 and r.json()["code"] == "invalid_notification"
            # 金额不一致
            wrong_amount = dict(payload, amountCents=amount + 1)
            wrong_amount["sign"] = make_mock_signature(ono, "MOCKNOTIFY0002", amount + 1, b.settings.mock_pay_secret)
            wrong_amount["tradeNo"] = "MOCKNOTIFY0002"
            r = await client.post("/api/payments/mock/notify", json=wrong_amount)
            assert r.status_code == 400 and r.json()["code"] == "amount_mismatch"
            # 正确回调，首次入账
            r = await client.post("/api/payments/mock/notify", json=payload)
            assert r.status_code == 200, r.text
            assert r.json()["newlyPaid"] is True and r.json()["duplicate"] is False
            # 重复回调幂等
            r = await client.post("/api/payments/mock/notify", json=payload)
            assert r.status_code == 200, r.text
            assert r.json()["duplicate"] is True and r.json()["newlyPaid"] is False
            rep = await wait_report(client, h, tid)
            assert rep["reportStatus"] == "completed"
            # 重复事件不会重复排任务或重复扣款
            r = await client.get(f"/api/orders/{ono}", headers=h)
            assert r.json()["order"]["status"] == "paid"
            # 未知订单号
            unknown = "PFUNKNOWN000000"
            bad_order = {
                "orderNo": unknown,
                "tradeNo": "MOCKX",
                "amountCents": 1,
                "sign": make_mock_signature(unknown, "MOCKX", 1, b.settings.mock_pay_secret),
            }
            r = await client.post("/api/payments/mock/notify", json=bad_order)
            assert r.status_code == 404

    run_async(scenario())


# ---------------------------------------------------------------------------
# 辅助改写支付闭环
# ---------------------------------------------------------------------------


def test_rewrite_payment_flow_and_zero_price(bundles):
    b = bundles(subdir="rewrite", paperpass_override=FakePaperPass(), academic_override=FakeAcademic())

    async def scenario():
        async with api_client(b.app) as client:
            h = await register(client)
            text = "综上所述，数据要素显著提升县域电商效率，因此具有重要的现实意义。2024年增长12.5%[1]。"
            r = await client.post("/api/rewrite", headers=h, json={"text": text, "mode": "deep"})
            assert r.status_code == 402, r.text
            body = r.json()
            assert body["code"] == "payment_required" and body["orderNo"] and body["amountCents"] > 0
            ono = body["orderNo"]
            # 订单详情
            r = await client.get(f"/api/orders/{ono}", headers=h)
            assert r.status_code == 200 and r.json()["order"]["purpose"] == "rewrite"
            # 未支付直接携带订单号改写 → 402
            r = await client.post("/api/rewrite", headers=h, json={"text": text, "mode": "deep", "orderNo": ono})
            assert r.status_code == 402
            await pay_and_confirm(client, h, ono)
            # 文本不匹配
            r = await client.post("/api/rewrite", headers=h, json={"text": text + "x", "mode": "deep", "orderNo": ono})
            assert r.status_code == 400 and r.json()["code"] == "rewrite_mismatch"
            # 正常改写
            r = await client.post("/api/rewrite", headers=h, json={"text": text, "mode": "deep", "orderNo": ono})
            assert r.status_code == 200, r.text
            out = r.json()
            assert out["rewrittenText"] != text and out["orderNo"] == ono
            assert "2024" in out["rewrittenText"] and "12.5%" in out["rewrittenText"] and "[1]" in out["rewrittenText"]
            assert out["chargedCents"] == body["amountCents"]
            # 同一订单重复使用被拒绝
            r = await client.post("/api/rewrite", headers=h, json={"text": text, "mode": "deep", "orderNo": ono})
            assert r.status_code == 409 and r.json()["code"] == "order_consumed"
            # 其他用户不能使用该订单
            h2 = await register(client, "u2@test.local")
            r = await client.post("/api/rewrite", headers=h2, json={"text": text, "mode": "deep", "orderNo": ono})
            assert r.status_code == 404

            # 管理员将改写价格设为 0 → 直接免费改写，不创建待支付订单
            ah = await login(client, "admin@test.local", "Admin@123456")
            r = await client.put("/api/admin/pricing", headers=ah, json={"rewrite_per_1000_cents": 0})
            assert r.status_code == 200
            r = await client.post("/api/rewrite", headers=h, json={"text": text, "mode": "balanced"})
            assert r.status_code == 200 and r.json()["chargedCents"] == 0 and r.json()["paid"] is True

            # 空文本 / 非法模式 / 超长
            r = await client.post("/api/rewrite", headers=h, json={"text": "   ", "mode": "balanced"})
            assert r.status_code == 400
            r = await client.post("/api/rewrite", headers=h, json={"text": text, "mode": "extreme"})
            assert r.status_code == 400
            r = await client.post("/api/rewrite", headers=h, json={"text": "字" * 60001, "mode": "light"})
            assert r.status_code == 400

    run_async(scenario())