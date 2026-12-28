"""验收标准 5/6 专项：普通用户检测默认不入库；管理员主动导入后才参与互查。"""
from __future__ import annotations

from helpers import FakeAcademic, FakePaperPass, api_client, login, register, run_async
from test_platform_flow import SAMPLE_TEXT, pay_and_confirm, upload_check, wait_report


def test_default_no_auto_ingest_and_admin_import_participates(bundles):
    b = bundles(subdir="adminlib", paperpass_override=FakePaperPass(similarity=0.0), academic_override=FakeAcademic(similarity=0.0))

    async def scenario():
        async with api_client(b.app) as client:
            h = await register(client, "student@test.local")
            ah = await login(client, "admin@test.local", "Admin@123456")

            # 用户创建自建库（初始为空）
            r = await client.post("/api/libraries", headers=h, json={"name": "2026 届毕业论文库", "scope": "class"})
            assert r.status_code == 201, r.text
            lid = r.json()["library"]["id"]
            r = await client.get(f"/api/libraries/{lid}", headers=h)
            assert r.status_code == 200 and r.json()["documents"] == []

            # 普通用户检测（未勾选入库）：论文不得自动进入自建库
            r = await upload_check(client, h, check_types="academic")
            assert r.status_code == 201, r.text
            up = r.json()
            await pay_and_confirm(client, h, up["orderNo"])
            payload = await wait_report(client, h, up["taskId"])
            assert payload["reportStatus"] == "completed"
            r = await client.get(f"/api/libraries/{lid}", headers=h)
            assert r.status_code == 200 and r.json()["documents"] == [], "普通检测不得自动入库"
            r = await client.get("/api/libraries", headers=h)
            only = [x for x in r.json()["items"] if x["id"] == lid][0]
            assert only["documentCount"] == 0

            # 管理员可查看所有自建库，并主动导入往届论文（管理员本身无需是成员）
            r = await client.get("/api/admin/libraries", headers=ah)
            assert r.status_code == 200 and any(x["id"] == lid for x in r.json()["items"])
            r = await client.post(
                f"/api/library/{lid}/import",
                headers=ah,
                files={"file": ("往届论文.txt", SAMPLE_TEXT.encode("utf-8"), "text/plain")},
            )
            assert r.status_code == 201, r.text
            imp = r.json()
            assert imp["created"] is True and imp["document"]["source"] == "manual"

            r = await client.get(f"/api/libraries/{lid}", headers=h)
            docs = r.json()["documents"]
            assert len(docs) == 1 and "content" not in docs[0] and "text" not in docs[0], "列表接口不得返回全文"

            # 管理员导入后，用户发起纵向互查可命中库内片段（管理员导入后才参与比对）
            r = await upload_check(client, h, check_types="private", extra={"libraryId": str(lid)})
            assert r.status_code == 201, r.text
            up2 = r.json()
            assert up2["requiresPayment"] is True and up2["orderNo"]
            await pay_and_confirm(client, h, up2["orderNo"])
            payload2 = await wait_report(client, h, up2["taskId"])
            assert payload2["reportStatus"] == "completed", payload2
            priv = payload2["report"]["private"]
            assert priv["status"] == "ok" and priv["similarity"] > 50
            assert priv["fragments"] and priv["fragments"][0]["sourceTitle"]
            # 报告下载正常
            r = await client.get(f"/api/check/{up2['taskId']}/report/download?format=md", headers=h)
            assert r.status_code == 200 and "自建库" in r.text

    run_async(scenario())