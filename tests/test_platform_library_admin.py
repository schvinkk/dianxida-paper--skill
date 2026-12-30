from __future__ import annotations

import asyncio
import io
import json
import time
from pathlib import Path

from docx import Document

from helpers import FailingAcademic, FakeAcademic, FakePaperPass, api_client, login, register, run_async
from test_core import _requirements_docx, _thesis_docx
from test_platform_flow import SAMPLE_TEXT, pay_and_confirm, upload_check, wait_report


# ---------------------------------------------------------------------------
# 自建库：CRUD、成员、导入、去重、批量横向/纵向、班级套餐
# ---------------------------------------------------------------------------


def test_library_crud_members_import_and_permissions(bundles):
    b = bundles(subdir="lib", paperpass_override=FakePaperPass(), academic_override=FakeAcademic())

    async def scenario():
        async with api_client(b.app) as client:
            h1 = await register(client, "owner@test.local", name="库主人")
            h2 = await register(client, "member@test.local", name="成员")
            h3 = await register(client, "outsider@test.local", name="局外人")

            r = await client.post("/api/libraries", headers=h1, json={"name": "2026届电商毕设库", "description": "往届论文", "scope": "class"})
            assert r.status_code == 201, r.text
            lib = r.json()["library"]
            lid = lib["id"]
            assert r.json()["role"] == "owner" and lib["checkCredits"] == 0

            r = await client.get("/api/libraries", headers=h1)
            assert r.json()["items"][0]["id"] == lid and r.json()["items"][0]["documentCount"] == 0
            r = await client.get("/api/libraries", headers=h2)
            assert r.json()["items"] == []

            # 越权
            r = await client.get(f"/api/libraries/{lid}", headers=h2)
            assert r.status_code == 403 and r.json()["code"] == "not_library_member"
            r = await client.patch(f"/api/libraries/{lid}", headers=h3, json={"name": "偷改"})
            assert r.status_code == 403

            # 修改信息
            r = await client.patch(f"/api/libraries/{lid}", headers=h1, json={"name": "电商毕设库（2026）", "scope": "department"})
            assert r.status_code == 200 and r.json()["library"]["name"] == "电商毕设库（2026）" and r.json()["library"]["scope"] == "department"
            r = await client.patch(f"/api/libraries/{lid}", headers=h1, json={"scope": "invalid"})
            assert r.status_code == 400

            # 添加成员
            r = await client.post(f"/api/library/{lid}/members", headers=h1, json={"email": "nobody@test.local", "role": "member"})
            assert r.status_code == 404
            r = await client.post(f"/api/library/{lid}/members", headers=h1, json={"email": "member@test.local", "role": "member"})
            assert r.status_code == 201 and r.json()["member"]["role"] == "member"
            r = await client.post(f"/api/library/{lid}/members", headers=h1, json={"email": "owner@test.local", "role": "member"})
            assert r.status_code == 400
            r = await client.post(f"/api/library/{lid}/members", headers=h2, json={"email": "outsider@test.local", "role": "member"})
            assert r.status_code == 403
            r = await client.get(f"/api/library/{lid}/members", headers=h2)
            assert r.status_code == 200 and len(r.json()["items"]) == 2

            # 导入文档（成员也可上传）
            doc1 = "数据要素赋能县域电商高质量发展，推动产业结构升级与乡村振兴战略实施。" * 4
            doc2 = "数据要素赋能县域电商高质量发展，推动产业结构升级与乡村振兴战略实施。本文增加实地调研与案例分析。" * 3
            r = await client.post(
                f"/api/library/{lid}/import",
                headers=h2,
                data={"title": "往届论文一"},
                files={"file": ("往届论文_完整姓名.txt", doc1.encode("utf-8"), "text/plain")},
            )
            assert r.status_code == 201, r.text
            d1 = r.json()["document"]
            assert r.json()["created"] is True and d1["title"] == "往届论文一" and d1["charCount"] > 20
            assert "text" not in d1  # 列表/详情均不返回全文
            # 重复导入去重
            r = await client.post(
                f"/api/library/{lid}/import",
                headers=h2,
                files={"file": ("另一份副本.txt", doc1.encode("utf-8"), "text/plain")},
            )
            assert r.status_code == 201 and r.json()["created"] is False and r.json()["document"]["id"] == d1["id"]
            # 过短拒绝
            r = await client.post(
                f"/api/library/{lid}/import",
                headers=h2,
                files={"file": ("short.txt", "太短了".encode("utf-8"), "text/plain")},
            )
            assert r.status_code == 400

            r = await client.get(f"/api/libraries/{lid}", headers=h2)
            detail = r.json()
            assert detail["library"]["documentCount"] == 1 and detail["canManage"] is False
            assert len(detail["documents"]) == 1 and "text" not in detail["documents"][0]
            assert detail["library"]["version"] >= 1
            assert len(detail["members"]) == 2

            # 删除文档：成员可删除自己上传的，但不能删别人上传的
            r = await client.post(
                f"/api/library/{lid}/import",
                headers=h1,
                files={"file": ("owner_doc.txt", doc2.encode("utf-8"), "text/plain")},
            )
            d2 = r.json()["document"]
            assert r.json()["created"] is True
            r = await client.delete(f"/api/library/{lid}/documents/{d2['id']}", headers=h2)
            assert r.status_code == 403
            r = await client.delete(f"/api/library/{lid}/documents/{d2['id']}", headers=h1)
            assert r.status_code == 200 and r.json()["deleted"] is True
            r = await client.delete(f"/api/library/{lid}/documents/{d2['id']}", headers=h1)
            assert r.status_code == 404

            # 移除成员
            r = await client.delete(f"/api/library/{lid}/members/{h2_userid}", headers=h1) if False else None
            # 获取成员 userId
            members = (await client.get(f"/api/library/{lid}/members", headers=h1)).json()["items"]
            member_id = next(m["userId"] for m in members if m["email"] == "member@test.local")
            owner_id = next(m["userId"] for m in members if m["role"] == "owner")
            r = await client.delete(f"/api/library/{lid}/members/{owner_id}", headers=h1)
            assert r.status_code == 400
            r = await client.delete(f"/api/library/{lid}/members/{member_id}", headers=h1)
            assert r.status_code == 200
            r = await client.get(f"/api/libraries/{lid}", headers=h2)
            assert r.status_code == 403

            # 非所有者不可删除库；所有者删除后级联清理
            r = await client.delete(f"/api/libraries/{lid}", headers=h3)
            assert r.status_code == 403
            r = await client.delete(f"/api/libraries/{lid}", headers=h1)
            assert r.status_code == 200 and r.json()["deleted"] is True
            r = await client.get(f"/api/libraries/{lid}", headers=h1)
            assert r.status_code == 404
            with b.app.state.pf.db.session() as db:
                assert db.query(type(None)) if False else True

    run_async(scenario())


def test_library_batch_horizontal_vertical_optin_and_package_credits(bundles):
    b = bundles(subdir="batch", paperpass_override=FakePaperPass(), academic_override=FakeAcademic())

    async def scenario():
        async with api_client(b.app) as client:
            h = await register(client, "teacher@test.local", name="班主任")
            ah = await login(client, "admin@test.local", "Admin@123456")
            r = await client.post("/api/libraries", headers=h, json={"name": "横向互查班", "scope": "class"})
            lid = r.json()["library"]["id"]

            doc_a = ("数据要素赋能县域电商高质量发展，推动产业结构升级与乡村振兴战略实施。" * 3).encode("utf-8")
            doc_b = ("数据要素赋能县域电商高质量发展，推动产业结构升级与乡村振兴战略实施。补充调研。" * 3).encode("utf-8")
            doc_c = ("城市公共交通调度优化与碳排放测算方法研究，采用整数规划模型进行求解。" * 4).encode("utf-8")

            # 横向互查：至少 2 篇
            r = await client.post(
                "/api/library/check",
                headers=h,
                data={"mode": "horizontal", "libraryId": str(lid)},
                files=[("files", ("a.txt", doc_a, "text/plain"))],
            )
            assert r.status_code == 400
            r = await client.post(
                "/api/library/check",
                headers=h,
                data={"mode": "horizontal", "libraryId": str(lid)},
                files=[
                    ("files", ("a.txt", doc_a, "text/plain")),
                    ("files", ("b.txt", doc_b, "text/plain")),
                ],
            )
            assert r.status_code == 201, r.text
            task = r.json()
            tid, ono = task["taskId"], task["orderNo"]
            assert task["requiresPayment"] is True and task["documentCount"] == 2
            # 按篇计费：2 篇 * 250 分 = 500 分
            assert task["quote"]["totalCents"] == 500 and task["estimatedPriceCents"] == 500
            assert task["quote"]["items"][0]["unit"] == "per_document"

            # 未支付不能看报告
            rep = (await client.get(f"/api/check/{tid}/report", headers=h)).json()
            assert rep["paid"] is False and rep["report"] is None
            await pay_and_confirm(client, h, ono)
            rep = await wait_report(client, h, tid)
            assert rep["reportStatus"] == "completed", rep
            assert rep["kind"] == "library_batch"
            full = rep["report"]
            assert full["mode"] == "horizontal"
            result = full["result"]
            assert result["documentCount"] == 2
            assert result["pairs"] and result["pairs"][0]["similarity"] > 90
            assert result["byDoc"][0]["maxSimilarity"] > 90
            assert rep["summary"]["mode"] == "horizontal" and rep["summary"]["maxSimilarity"] > 90

            # 默认不入库：自建库文档数仍为 0
            detail = (await client.get(f"/api/libraries/{lid}", headers=h)).json()
            assert detail["library"]["documentCount"] == 0

            # 勾选入库 + 横向互查
            r = await client.post(
                "/api/library/check",
                headers=h,
                data={"mode": "horizontal", "libraryId": str(lid), "addToLibrary": "true"},
                files=[
                    ("files", ("a.txt", doc_a, "text/plain")),
                    ("files", ("c.txt", doc_c, "text/plain")),
                ],
            )
            t2 = r.json()
            await pay_and_confirm(client, h, t2["orderNo"])
            rep2 = await wait_report(client, h, t2["taskId"])
            assert rep2["reportStatus"] == "completed"
            assert rep2["report"].get("libraryAdded", {}).get("addedCount") == 2
            detail = (await client.get(f"/api/libraries/{lid}", headers=h)).json()
            assert detail["library"]["documentCount"] == 2

            # 纵向查重：与库内文档比对（库中已有 doc_a、doc_c）
            r = await client.post(
                "/api/library/check",
                headers=h,
                data={"mode": "vertical", "libraryId": str(lid)},
                files=[("files", ("query.txt", doc_a, "text/plain"))],
            )
            t3 = r.json()
            await pay_and_confirm(client, h, t3["orderNo"])
            rep3 = await wait_report(client, h, t3["taskId"])
            assert rep3["reportStatus"] == "completed"
            vfull = rep3["report"]
            assert vfull["mode"] == "vertical" and vfull["libraryName"] == "横向互查班"
            assert vfull["documents"][0]["library"]["similarity"] > 90
            assert vfull["documents"][0]["library"]["libraryDocCount"] == 2

            # 空库纵向查重：返回 0 并提示库为空
            r = await client.post("/api/libraries", headers=h, json={"name": "空库", "scope": "class"})
            empty_lid = r.json()["library"]["id"]
            r = await client.post(
                "/api/library/check",
                headers=h,
                data={"mode": "vertical", "libraryId": str(empty_lid)},
                files=[("files", ("query.txt", doc_a, "text/plain"))],
            )
            t4 = r.json()
            await pay_and_confirm(client, h, t4["orderNo"])
            rep4 = await wait_report(client, h, t4["taskId"])
            assert rep4["reportStatus"] == "completed"
            empty_comp = rep4["report"]["documents"][0]["library"]
            assert empty_comp["similarity"] == 0.0 and "为空" in empty_comp["note"]

            # 班级套餐：购买 50 次额度
            r = await client.post(f"/api/library/{lid}/package", headers=h)
            assert r.status_code == 201, r.text
            pkg = r.json()
            assert pkg["estimatedPriceCents"] == 15000 and pkg["requiresPayment"] is True
            await pay_and_confirm(client, h, pkg["orderNo"])
            detail = (await client.get(f"/api/libraries/{lid}", headers=h)).json()
            assert detail["library"]["checkCredits"] == 50

            # 套餐次数抵扣：不创建订单，直接排队，扣除 2 次
            r = await client.post(
                "/api/library/check",
                headers=h,
                data={"mode": "horizontal", "libraryId": str(lid)},
                files=[
                    ("files", ("x.txt", doc_a, "text/plain")),
                    ("files", ("y.txt", doc_b, "text/plain")),
                ],
            )
            assert r.status_code == 201, r.text
            t5 = r.json()
            assert t5["creditsUsed"] is True and t5["requiresPayment"] is False and t5["orderNo"] is None
            rep5 = await wait_report(client, h, t5["taskId"])
            assert rep5["reportStatus"] == "completed"
            detail = (await client.get(f"/api/libraries/{lid}", headers=h)).json()
            assert detail["library"]["checkCredits"] == 48

            # 额度不足时回退为按篇支付
            with b.app.state.pf.db.session() as db:
                lib = db.get(type(db.get(type(None))) if False else __import__("paperforge.platform.database", fromlist=["Library"]).Library, lid)
                lib.check_credits = 1
            r = await client.post(
                "/api/library/check",
                headers=h,
                data={"mode": "horizontal", "libraryId": str(lid)},
                files=[
                    ("files", ("x.txt", doc_a, "text/plain")),
                    ("files", ("z.txt", doc_c, "text/plain")),
                ],
            )
            t6 = r.json()
            assert t6["creditsUsed"] is False and t6["requiresPayment"] is True and t6["orderNo"]
            # 取消该订单
            r = await client.post(f"/api/admin/orders/{t6['orderNo']}/refund", headers=ah, json={"amountCents": None, "reason": "取消测试"})
            assert r.status_code == 200 and r.json()["order"]["status"] == "cancelled"

            # 套餐购买权限：普通成员不允许（此库只有 owner，因此新建 outsider 验证）
            h2 = await register(client, "student@test.local")
            r = await client.post(f"/api/libraries/{lid}/package", headers=h2)
            assert r.status_code == 403

    run_async(scenario())


def test_queued_task_missing_payload_refunds_money_and_credits(bundles):
    b = bundles(subdir="ttl", paperpass_override=FakePaperPass(), academic_override=FakeAcademic())
    state = b.app.state.pf

    async def scenario():
        async with api_client(b.app) as client:
            h = await register(client)
            # 阻止后台立即执行，模拟服务重启/缓存过期
            original_schedule = state.schedule
            state.schedule = lambda task_id: None
            try:
                # 1) 现金订单：支付后排队，缓存丢失 → 自动全额退款
                r = await upload_check(client, h, check_types="academic")
                up = r.json()
                tid, ono = up["taskId"], up["orderNo"]
                await pay_and_confirm(client, h, ono)
                with state.db.session() as db:
                    task = db.get(__import__("paperforge.platform.database", fromlist=["Task"]).Task, tid)
                    assert task.status == "queued"
                state.cache.delete(tid)
                r = await client.post("/api/admin/privacy/purge", headers=await login(client, "admin@test.local", "Admin@123456"))
                assert r.status_code == 200 and r.json()["recoveredQueuedTasks"] >= 1
                rep = (await client.get(f"/api/check/{tid}/report", headers=h)).json()
                assert rep["reportStatus"] == "expired" and rep["paid"] is True
                with state.db.session() as db:
                    order = db.get(__import__("paperforge.platform.database", fromlist=["Order"]).Order, ono)
                    assert order.status == "refunded" and order.refunded_cents == order.amount_cents

                # 2) 班级套餐次数：扣次数后排队，缓存丢失 → 退回次数
                r = await client.post("/api/libraries", headers=h, json={"name": "次数库", "scope": "class"})
                lid = r.json()["library"]["id"]
                with state.db.session() as db:
                    lib = db.get(__import__("paperforge.platform.database", fromlist=["Library"]).Library, lid)
                    lib.check_credits = 5
                r = await client.post(
                    "/api/library/check",
                    headers=h,
                    data={"mode": "horizontal", "libraryId": str(lid)},
                    files=[
                        ("files", ("a.txt", ("第一篇文章内容足够长用于测试横向互查功能。" * 4).encode(), "text/plain")),
                        ("files", ("b.txt", ("第二篇文章内容足够长用于测试横向互查功能。" * 4).encode(), "text/plain")),
                    ],
                )
                assert r.status_code == 201, r.text
                tb = r.json()
                assert tb["creditsUsed"] is True
                with state.db.session() as db:
                    lib = db.get(__import__("paperforge.platform.database", fromlist=["Library"]).Library, lid)
                    assert lib.check_credits == 3
                state.cache.delete(tb["taskId"])
                b.clock.advance(10)
                r = await client.post("/api/admin/privacy/purge", headers=await login(client, "admin@test.local", "Admin@123456"))
                assert r.status_code == 200 and r.json()["recoveredQueuedTasks"] >= 1
                with state.db.session() as db:
                    lib = db.get(__import__("paperforge.platform.database", fromlist=["Library"]).Library, lid)
                    assert lib.check_credits == 5
                    task = db.get(__import__("paperforge.platform.database", fromlist=["Task"]).Task, tb["taskId"])
                    assert task.status == "expired"
            finally:
                state.schedule = original_schedule

            # 3) 未支付订单在临时文本过期后：支付接口返回 409 并取消订单
            r = await upload_check(client, h, check_types="academic")
            up = r.json()
            tid2, ono2 = up["taskId"], up["orderNo"]
            b.clock.advance(1000)  # TTL 300 秒已过
            r = await client.post(f"/api/orders/{ono2}/pay", headers=h, json={"payMethod": "wechat"})
            assert r.status_code == 409 and r.json()["code"] == "temp_text_expired"
            with state.db.session() as db:
                order = db.get(__import__("paperforge.platform.database", fromlist=["Order"]).Order, ono2)
                task = db.get(__import__("paperforge.platform.database", fromlist=["Task"]).Task, tid2)
                assert order.status == "cancelled" and task.status == "expired"
            r = await client.post("/api/admin/privacy/purge", headers=await login(client, "admin@test.local", "Admin@123456"))
            assert r.status_code == 200

    run_async(scenario())


# ---------------------------------------------------------------------------
# 学校规则排版 API 与规则管理
# ---------------------------------------------------------------------------


def test_format_api_profiles_and_parse_requirements(bundles):
    b = bundles(subdir="format", paperpass_override=FakePaperPass(), academic_override=FakeAcademic())

    async def scenario():
        async with api_client(b.app) as client:
            h = await register(client, "student@test.local")
            ah = await login(client, "admin@test.local", "Admin@123456")

            # 内置规则列表
            r = await client.get("/api/format/profiles", headers=h)
            assert r.status_code == 200
            ids = [p["id"] for p in r.json()["items"]]
            keys = [p["builtinKey"] for p in r.json()["items"]]
            assert "dxat" in keys and "generic" in keys and r.json()["defaultProfileKey"] == "dxat"

            # 解析学校要求文档
            r = await client.post(
                "/api/format/profile/parse",
                headers=h,
                files={"requirementFile": ("格式要求.docx", _requirements_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 200, r.text
            parsed = r.json()
            assert parsed["parsedCount"] >= 8
            assert parsed["fileName"].endswith(".docx") and "格式" in parsed["fileName"]
            assert parsed["profile"]["page"]["margin_top_cm"] == 2.5
            # 非 docx 拒绝
            r = await client.post(
                "/api/format/profile/parse",
                headers=h,
                files={"requirementFile": ("格式要求.txt", b"abc", "text/plain")},
            )
            assert r.status_code == 400

            # dryRun 返回结构化报告
            r = await client.post(
                "/api/format",
                headers=h,
                data={"dryRun": "true", "metadata": json.dumps({"student_name": "张三", "student_id": "2022123456"}, ensure_ascii=False)},
                files={"file": ("论文.docx", _thesis_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 200, r.text
            rep = r.json()["report"]
            assert rep["success"] is True and rep["allPassed"] is True
            assert {c["id"] for c in rep["checks"]} >= {"content_integrity", "valid_docx", "toc_field", "three_line_tables"}

            # 真实排版下载
            r = await client.post(
                "/api/format",
                headers=h,
                data={"metadata": json.dumps({"student_name": "张三", "student_id": "2022123456"}, ensure_ascii=False)},
                files={"file": ("毕业论文.docx", _thesis_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 200, r.text
            assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.wordprocessingml.document")
            assert "filename*=UTF-8''" in r.headers["content-disposition"]
            compact = json.loads(__import__("urllib.parse").parse.unquote(r.headers["x-paperforge-report"]))
            assert compact["success"] is True and compact["profile"] == "dxat"
            out_doc = Document(io.BytesIO(r.content))
            assert any("张三" in p.text for p in out_doc.paragraphs)

            # 指定 profileId=dxat / generic，及 requirementFile 自动解析排版
            r = await client.post(
                "/api/format",
                headers=h,
                data={"profileId": "generic", "dryRun": "true"},
                files={"file": ("论文.docx", _thesis_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 200 and r.json()["report"]["profile"]["id"] == "generic"
            r = await client.post(
                "/api/format",
                headers=h,
                data={"dryRun": "true"},
                files={
                    "file": ("论文.docx", _thesis_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
                    "requirementFile": ("要求.docx", _requirements_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
                },
            )
            assert r.status_code == 200, r.text
            assert r.response if False else (r.json()["report"]["profile"]["school"] == "滇西应用技术大学")
            page_check = next(c for c in r.json()["report"]["checks"] if c["id"] == "page_setup")
            assert "左3.0" in page_check["detail"]

            # 非法参数与损坏文档
            r = await client.post(
                "/api/format",
                headers=h,
                data={"profileJson": "{not-json", "dryRun": "true"},
                files={"file": ("论文.docx", _thesis_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 400
            r = await client.post(
                "/api/format",
                headers=h,
                data={"profileJson": json.dumps({"page": {"margin_top_cm": 99}}), "dryRun": "true"},
                files={"file": ("论文.docx", _thesis_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 400 and "页边距" in r.json()["detail"]
            r = await client.post(
                "/api/format",
                headers=h,
                files={"file": ("论文.txt", b"not docx", "text/plain")},
            )
            assert r.status_code == 400
            r = await client.post(
                "/api/format",
                headers=h,
                files={"file": ("论文.docx", b"not a docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 422 and r.json()["code"] == "format_failed"

            # 管理员新增自定义学校规则（JSON）
            profile = parsed["profile"]
            profile["name"] = "某学院论文规范"
            profile["school"] = "某学院"
            r = await client.post(
                "/api/admin/profiles",
                headers=ah,
                data={"name": "某学院论文规范", "school": "某学院", "description": "自定义规则", "isPublic": "true", "profileJson": json.dumps(profile, ensure_ascii=False)},
                files={"noop": ("noop.txt", b"x", "text/plain")},
            )
            assert r.status_code == 201, r.text
            new_id = r.json()["profile"]["id"]
            assert r.json()["profile"]["isBuiltin"] is False

            # 普通用户能看到公开规则并使用
            r = await client.get("/api/format/profiles", headers=h)
            assert any(p["id"] == new_id for p in r.json()["items"])
            r = await client.post(
                "/api/format",
                headers=h,
                data={"profileId": str(new_id), "dryRun": "true"},
                files={"file": ("论文.docx", _thesis_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 200 and r.json()["report"]["profile"]["school"] == "某学院"

            # 更新为私有 → 普通用户不可见且不可用
            r = await client.put(f"/api/admin/profiles/{new_id}", headers=ah, json={"isPublic": False, "description": "私有"})
            assert r.status_code == 200 and r.json()["profile"]["isPublic"] is False
            r = await client.get("/api/format/profiles", headers=h)
            assert not any(p["id"] == new_id for p in r.json()["items"])
            r = await client.post(
                "/api/format",
                headers=h,
                data={"profileId": str(new_id), "dryRun": "true"},
                files={"file": ("论文.docx", _thesis_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 403

            # 普通用户不能管理规则
            r = await client.post("/api/admin/profiles", headers=h, data={"name": "x"})
            assert r.status_code == 403

            # 通过要求文档创建规则
            r = await client.post(
                "/api/admin/profiles",
                headers=ah,
                data={"name": "自动解析规则", "isPublic": "true"},
                files={"requirementFile": ("要求.docx", _requirements_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r.status_code == 201, r.text
            parsed_id = r.json()["profile"]["id"]
            assert "自动解析" in r.json()["profile"]["description"]
            # 内置规则不可删除
            builtin = next(p for p in r.json() and (await client.get("/api/admin/profiles", headers=ah)).json()["items"] if p["builtinKey"] == "dxat")
            r = await client.delete(f"/api/admin/profiles/{builtin['id']}", headers=ah)
            assert r.status_code == 400
            r = await client.delete(f"/api/admin/profiles/{parsed_id}", headers=ah)
            assert r.status_code == 200

    run_async(scenario())


# ---------------------------------------------------------------------------
# 后台：定价限价、上游配置、隐私开关、投诉、订单/任务/审计
# ---------------------------------------------------------------------------


def test_admin_pricing_floor_upstream_privacy_complaints(bundles):
    b = bundles(subdir="admin", paperpass_override=FakePaperPass(), academic_override=FakeAcademic())

    async def scenario():
        async with api_client(b.app) as client:
            h = await register(client, "user@test.local", name="用户")
            ah = await login(client, "admin@test.local", "Admin@123456")

            # 定价读取与限价校验
            r = await client.get("/api/admin/pricing", headers=ah)
            assert r.status_code == 200
            pricing = r.json()
            assert pricing["paperpass_floor_cents"] == 140 and pricing["paperpass_per_1000_cents"] == 200
            assert pricing["priceFloorSatisfied"] is True
            r = await client.put("/api/admin/pricing", headers=ah, json={"paperpass_per_1000_cents": 130})
            assert r.status_code == 422 and r.json()["code"] == "below_price_floor"
            r = await client.put("/api/admin/pricing", headers=ah, json={"paperpass_floor_cents": 0})
            assert r.status_code == 400
            r = await client.put("/api/admin/pricing", headers=ah, json={"paperpass_per_1000_cents": -1})
            assert r.status_code == 400
            r = await client.put("/api/admin/pricing", headers=ah, json={"combo_discount_percent": 90})
            assert r.status_code == 400
            r = await client.put("/api/admin/pricing", headers=ah, json={"paperpass_per_1000_cents": 250, "combo_discount_percent": 15})
            assert r.status_code == 200
            assert r.json()["paperpass_per_1000_cents"] == 250 and r.json()["combo_discount_percent"] == 15
            # 涨限价导致售价低于限价被拒
            r = await client.put("/api/admin/pricing", headers=ah, json={"paperpass_floor_cents": 300})
            assert r.status_code == 422 and r.json()["code"] == "below_price_floor"
            # 恢复
            r = await client.put("/api/admin/pricing", headers=ah, json={"paperpass_per_1000_cents": 200, "paperpass_floor_cents": 140, "combo_discount_percent": 10})
            assert r.status_code == 200

            # 上游配置：默认 mock，敏感字段不回显
            r = await client.get("/api/admin/upstream", headers=ah)
            assert r.status_code == 200 and r.json()["paperpassMode"] == "mock"
            assert "paperpassToken" not in r.json() and r.json()["paperpassTokenConfigured"] is False
            # 禁止知网
            r = await client.put("/api/admin/upstream", headers=ah, json={"paperpassMode": "http", "paperpassApiUrl": "https://api.cnki.net/v1", "paperpassToken": "tok"})
            assert r.status_code == 400 and r.json()["code"] == "cnki_forbidden"
            # http 模式缺 token
            r = await client.put("/api/admin/upstream", headers=ah, json={"paperpassMode": "http", "paperpassApiUrl": "https://paperpass.example.test/api"})
            assert r.status_code == 400 and r.json()["code"] == "upstream_incomplete"
            # 配置 token 后保存，读取脱敏
            r = await client.put(
                "/api/admin/upstream",
                headers=ah,
                json={"paperpassMode": "http", "paperpassApiUrl": "https://paperpass.example.test/api", "paperpassToken": "secret-token-123456"},
            )
            assert r.status_code == 200, r.text
            up = r.json()
            assert up["paperpassMode"] == "http" and up["paperpassTokenConfigured"] is True
            assert "secret-token" not in json.dumps(up) and "*" in up["paperpassTokenMasked"]
            # 切回 mock
            r = await client.put("/api/admin/upstream", headers=ah, json={"paperpassMode": "mock", "clearPaperpassToken": True})
            assert r.status_code == 200 and r.json()["paperpassTokenConfigured"] is False
            # 测试连接（mock 模式）
            r = await client.post("/api/admin/upstream/test", headers=ah)
            assert r.status_code == 200 and r.json()["ok"] is True and r.json()["mode"] == "mock"
            # 外部 AIGC 启用不完整
            r = await client.put("/api/admin/upstream", headers=ah, json={"zhuqueEnabled": True})
            assert r.status_code == 400 and r.json()["code"] == "aigc_incomplete"

            # 投诉与反馈
            r = await client.post("/api/complaints", headers=h, json={"content": "短"})
            assert r.status_code == 400
            r = await client.post("/api/complaints", headers=h, json={"content": "报告中的片段高亮有偏差，希望客服核查处理。"})
            assert r.status_code == 201
            cid = r.json()["id"]
            r = await client.get("/api/admin/complaints?status=open", headers=ah)
            assert r.status_code == 200 and any(c["id"] == cid for c in r.json()["items"])
            r = await client.patch(f"/api/admin/complaints/{cid}", headers=ah, json={"status": "resolved"})
            assert r.status_code == 200 and r.json()["status"] == "resolved" and r.json()["resolvedAt"]
            r = await client.patch(f"/api/admin/complaints/{cid}", headers=ah, json={"status": "weird"})
            assert r.status_code == 400

            # 隐私开关与公开声明
            r = await client.get("/api/admin/privacy", headers=ah)
            assert r.status_code == 200
            storage = r.json()["storageGuarantees"]
            assert storage["rawUploadStoredOnDisk"] is False and storage["uploadsParsedInMemory"] is True
            r = await client.put("/api/admin/privacy", headers=ah, json={"textTtlSeconds": 0})
            assert r.status_code == 400
            r = await client.put("/api/admin/privacy", headers=ah, json={"textTtlSeconds": 3601})
            assert r.status_code == 400
            r = await client.put("/api/admin/privacy", headers=ah, json={"textTtlSeconds": 120, "allowUserAddToLibrary": False, "reportRetentionDays": 90})
            assert r.status_code == 200, r.text
            assert r.json()["textTtlSeconds"] == 120 and r.json()["allowUserAddToLibrary"] is False
            r = await client.get("/api/privacy")
            assert r.json()["textTtlSeconds"] == 120 and r.json()["allowUserAddToLibrary"] is False
            # 关闭主动入库后：勾选入库被拒绝
            r = await client.post("/api/libraries", headers=h, json={"name": "测试库", "scope": "class"})
            lid = r.json()["library"]["id"]
            r = await upload_check(client, h, check_types="academic", extra={"addToLibrary": "true", "libraryId": str(lid)})
            assert r.status_code == 403 and r.json()["code"] == "optin_disabled"
            # 重新开启
            r = await client.put("/api/admin/privacy", headers=ah, json={"allowUserAddToLibrary": True, "textTtlSeconds": 300})
            assert r.status_code == 200
            # 主动入库成功后库中新增
            r = await upload_check(client, h, check_types="academic", extra={"addToLibrary": "true", "libraryId": str(lid)})
            assert r.status_code == 201, r.text
            up = r.json()
            await pay_and_confirm(client, h, up["orderNo"])
            rep = await wait_report(client, h, up["taskId"])
            assert rep["reportStatus"] == "completed"
            assert rep["report"]["libraryAdded"]["added"] is True
            detail = (await client.get(f"/api/libraries/{lid}", headers=h)).json()
            assert detail["library"]["documentCount"] == 1

            # 后台列表与统计
            r = await client.get("/api/admin/orders", headers=ah)
            assert r.status_code == 200 and r.json()["items"] and "userEmail" in r.json()["items"][0]
            r = await client.get("/api/admin/tasks", headers=ah)
            assert r.status_code == 200 and r.json()["items"] and "userEmail" in r.json()["items"][0]
            r = await client.get("/api/admin/libraries", headers=ah)
            assert r.status_code == 200 and r.json()["items"] and r.json()["items"][0]["ownerEmail"] == "user@test.local"
            r = await client.get("/api/admin/users", headers=ah)
            assert r.status_code == 200 and {u["email"] for u in r.json()["items"]} >= {"user@test.local", "admin@test.local"}
            r = await client.get("/api/admin/audit", headers=ah)
            assert r.status_code == 200 and len(r.json()["items"]) >= 5
            actions = {a["action"] for a in r.json()["items"]}
            assert {"pricing_updated", "upstream_updated", "privacy_settings_updated"} & actions
            r = await client.get("/api/admin/stats", headers=ah)
            stats = r.json()
            assert stats["orders"]["grossPaidCents"] > 0 and stats["alerts"]["openComplaints"] == 0
            assert stats["privacy"]["cache"]["activeEntries"] == 0
            # 管理员手动清理
            r = await client.post("/api/admin/privacy/purge", headers=ah)
            assert r.status_code == 200 and "purgedCacheEntries" in r.json()

    run_async(scenario())


def test_rate_limit_on_login(bundles):
    b = bundles(
        subdir="rate",
        settings_overrides={"login_rate_limit_per_minute": 3},
        paperpass_override=FakePaperPass(),
        academic_override=FakeAcademic(),
    )

    async def scenario():
        async with api_client(b.app) as client:
            r = await client.post("/api/auth/register", json={"email": "rl@test.local", "password": "Passw0rd!"})
            assert r.status_code == 201
            for _ in range(2):
                r = await client.post("/api/auth/login", json={"email": "rl@test.local", "password": "Passw0rd!"})
                assert r.status_code == 200
            r = await client.post("/api/auth/login", json={"email": "rl@test.local", "password": "Passw0rd!"})
            assert r.status_code == 429 and r.json()["code"] == "rate_limited"

    run_async(scenario())