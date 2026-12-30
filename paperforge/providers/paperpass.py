"""PaperPass 上游适配层（真实 HTTP 适配 + 本地演示 Mock）。

接口契约：
- submitTask(text, fileName, wordCount)
- queryTask(taskId)
- getReport(taskId)
- getBalance()

说明：不同对接渠道的 PaperPass 上游字段可能存在差异，PaperPassClient 使用可配置的端点路径
（PAPERFORGE_PAPERPASS_ENDPOINTS_JSON）和宽松字段归一化；上线前请用 /api/admin/upstream/test
验证余额与一份真实报告，再切换模式。未配置凭证时默认使用明确标注的 Mock 演示模式。
"""
from __future__ import annotations

import json
import os
import re
import time
from abc import ABC, abstractmethod
from typing import Any, Callable

import httpx

from ..similarity import SimilarityEngine, SourceDocument


class PaperPassError(RuntimeError):
    """PaperPass 适配层错误（可安全展示给管理员/用户，不含正文或 Token）。"""


# 仅用于演示模式的合成语料，不是真实论文库
_DEMO_CORPUS = [
    SourceDocument(
        id="demo-public-1",
        title="公共政经语料示例：数字化转型与高质量发展",
        text=(
            "随着数字经济的快速发展，数字化转型已经成为推动高质量发展的重要引擎。"
            "组织需要通过数据要素、业务流程再造与技术融合，持续提升治理能力和服务效能。"
            "在此过程中，应统筹发展与安全，完善数字基础设施，强化数据治理，促进资源共享与协同创新。"
        ),
        source_type="paperpass_demo",
        extra={"provider": "paperpass_mock_demo"},
    ),
    SourceDocument(
        id="demo-public-2",
        title="公共学术语料示例：人工智能与教育变革",
        text=(
            "人工智能技术正在深刻改变教育形态与学习方式。"
            "个性化学习、智能评测和教学辅助系统能够提升教学效率，但也带来数据隐私、算法公平与学术诚信等问题。"
            "因此，需要在制度规范、技术治理与师生数字素养之间建立协同机制。"
        ),
        source_type="paperpass_demo",
        extra={"provider": "paperpass_mock_demo"},
    ),
    SourceDocument(
        id="demo-public-3",
        title="公共学术语料示例：毕业论文质量保障",
        text=(
            "毕业论文质量保障是人才培养的重要环节。"
            "通过选题审核、过程管理、学术规范教育和多维度质量评价，可以提升学生的研究能力与写作水平。"
            "高校应完善质量监控体系，明确指导教师职责，加强学术诚信建设。"
        ),
        source_type="paperpass_demo",
        extra={"provider": "paperpass_mock_demo"},
    ),
]


class PaperPassProvider(ABC):
    provider_name = "paperpass"
    provider_mode = "http"

    @abstractmethod
    def submitTask(self, text: str, fileName: str, wordCount: int) -> dict:
        raise NotImplementedError

    @abstractmethod
    def queryTask(self, taskId: str) -> dict:
        raise NotImplementedError

    @abstractmethod
    def getReport(self, taskId: str) -> dict:
        raise NotImplementedError

    @abstractmethod
    def getBalance(self) -> dict:
        raise NotImplementedError

    def run_check(self, text: str, fileName: str, wordCount: int) -> dict:
        submitted = self.submitTask(text, fileName, wordCount)
        task_id = submitted.get("taskId") or submitted.get("task_id") or ""
        if not task_id:
            raise PaperPassError("PaperPass 上游未返回任务编号")
        query = self.queryTask(task_id)
        if query.get("status") == "failed":
            raise PaperPassError("PaperPass 检测失败：" + (query.get("error") or "上游返回失败状态")[:80])
        report = self.getReport(task_id)
        report.setdefault("provider", f"paperpass_{self.provider_mode}")
        report.setdefault("providerMode", self.provider_mode)
        report.setdefault("providerModeLabel", "真实 PaperPass 上游" if self.provider_mode == "http" else "演示模式（非真实 PaperPass）")
        report.setdefault("status", "completed")
        report["taskId"] = task_id
        return report


class MockPaperPassProvider(PaperPassProvider):
    """本地演示模式：用本地合成语料模拟 PaperPass 报告结构，绝不冒充真实结果。

    设置 PAPERFORGE_PAPERPASS_MODE=http 并提供 api_url/api_token 后切换为真实上游。
    定价限价等规则与真实模式一致，便于完整验收上传→支付→报告闭环。
    """

    provider_name = "paperpass_mock"
    provider_mode = "mock"

    def __init__(self, minimum_floor_yuan: float = 1.4):
        self.minimum_floor_yuan = minimum_floor_yuan
        self._tasks: dict[str, dict] = {}
        self._engine = SimilarityEngine()
        self._seq = 0

    def submitTask(self, text: str, fileName: str, wordCount: int) -> dict:
        self._seq += 1
        task_id = f"mockpp-{int(time.time())}-{self._seq}"
        result = self._engine.check(text, _DEMO_CORPUS)
        result["similarity"] = 0.0 if result.get("totalChars", 0) < 30 else result["similarity"]
        self._tasks[task_id] = {"status": "completed", "text": text}
        # 不长期持有正文：仅保留到 query/report 调用，Mock 在报告生成后立即删除
        report = {
            "provider": "paperpass_mock",
            "providerMode": "mock",
            "providerModeLabel": "演示模式（非真实 PaperPass）",
            "status": "completed",
            "similarity": result["similarity"],
            "citationRate": result["citationRate"],
            "matchedChars": result["matchedChars"],
            "totalChars": result["totalChars"],
            "fragments": result["fragments"],
            "sources": result["sources"],
            "engine": result["engine"],
            "note": "当前为演示模式：报告由本地合成语料模拟，仅用于验证上传→支付→报告流程，不代表 PaperPass 真实结果。",
            "disclaimer": "PaperPass 上游是否留存提交内容以其官方协议为准；生产环境须在隐私政策中披露。",
        }
        self._reports = getattr(self, "_reports", {})
        self._reports[task_id] = report
        # 报告生成后清除内存中的本文，并限制演示报告缓存数量，避免长期运行时内存无限增长
        if hasattr(self, "_tasks") and task_id in self._tasks:
            self._tasks[task_id].pop("text", None)
        if len(self._reports) > 100:
            for old_key in list(self._reports.keys())[: len(self._reports) - 100]:
                self._reports.pop(old_key, None)
                self._tasks.pop(old_key, None)
        return {"taskId": task_id, "status": "completed"}

    def queryTask(self, taskId: str) -> dict:
        if taskId not in self._tasks:
            raise PaperPassError("PaperPass 演示任务不存在")
        return {"taskId": taskId, "status": "completed", "progress": 100}

    def getReport(self, taskId: str) -> dict:
        reports = getattr(self, "_reports", {})
        if taskId not in reports:
            raise PaperPassError("PaperPass 演示报告不存在或已过期")
        return reports[taskId]

    def getBalance(self) -> dict:
        return {
            "balance": 9999.0,
            "currency": "CNY",
            "available": True,
            "mode": "mock",
            "note": "演示模式余额为固定值，不代表真实上游余额",
        }


def _deep_find(payload: Any, candidate_keys: tuple[str, ...]) -> Any:
    """在常见嵌套结构 data/result 中查找字段。"""
    if not isinstance(payload, dict):
        return None
    for key in candidate_keys:
        if key in payload and payload[key] is not None:
            return payload[key]
    for container in ("data", "result", "report", "payload"):
        sub = payload.get(container)
        if isinstance(sub, dict):
            found = _deep_find(sub, candidate_keys)
            if found is not None:
                return found
    return None


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        m = re.search(r"-?\d+(?:\.\d+)?", value.replace(",", ""))
        if m:
            try:
                return float(m.group(0))
            except ValueError:
                return None
    return None


def _to_percentage(value: Any) -> float:
    num = _to_float(value)
    if num is None:
        return 0.0
    if 0 < num <= 1.0:
        num *= 100.0
    return round(max(0.0, min(100.0, num)), 1)


def _safe_url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    url = value.strip()
    if url.startswith(("http://", "https://")) and len(url) <= 500:
        return url
    return None


def _normalize_status(value: Any) -> str:
    s = str(value or "").strip().lower()
    if s in ("completed", "complete", "done", "success", "succeeded", "finished", "ok", "2", "3"):
        return "completed"
    if s in ("failed", "fail", "error", "errored", "-1", "4"):
        return "failed"
    if s in ("processing", "running", "pending", "queued", "waiting", "submitted", "1", "0"):
        return "pending"
    return "pending"


class PaperPassClient(PaperPassProvider):
    """真实 PaperPass HTTP 适配器（可注入 httpx transport 做离线测试）。"""

    provider_name = "paperpass"
    provider_mode = "http"

    DEFAULT_ENDPOINTS = {
        "submit": "/submit",
        "query": "/query/{task_id}",
        "report": "/report/{task_id}",
        "balance": "/balance",
    }

    def __init__(
        self,
        base_url: str,
        api_token: str,
        *,
        timeout: float = 15.0,
        endpoints: dict[str, str] | None = None,
        poll_interval: float = 1.0,
        poll_timeout: float = 45.0,
        transport: httpx.BaseTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        base_url = (base_url or "").strip().rstrip("/")
        api_token = (api_token or "").strip()
        if not base_url.startswith(("http://", "https://")):
            raise PaperPassError("PaperPass 上游地址必须以 http:// 或 https:// 开头")
        if not api_token:
            raise PaperPassError("PaperPass 上游 Token 未配置")
        self.base_url = base_url
        self._api_token = api_token
        self.timeout = timeout
        self.endpoints = dict(self.DEFAULT_ENDPOINTS)
        if endpoints:
            self.endpoints.update(endpoints)
        self.poll_interval = max(0.0, float(poll_interval))
        self.poll_timeout = max(0.1, float(poll_timeout))
        self.sleep_fn = sleep_fn
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "PaperForge/1.0",
        }

    def _request(self, method: str, path: str, *, json_body: dict | None = None, params: dict | None = None) -> dict:
        url = self.base_url + path
        try:
            resp = self._client.request(method, url, json=json_body, params=params, headers=self._headers())
        except httpx.TimeoutException as exc:
            raise PaperPassError("PaperPass 上游连接超时") from exc
        except httpx.HTTPError as exc:
            raise PaperPassError("PaperPass 上游网络异常") from exc
        if resp.status_code in (401, 403):
            raise PaperPassError("PaperPass 凭证无效或无权限")
        if resp.status_code == 429:
            raise PaperPassError("PaperPass 上游限流，请稍后重试")
        if resp.status_code >= 400:
            raise PaperPassError(f"PaperPass 上游返回 HTTP {resp.status_code}")
        try:
            payload = resp.json()
        except ValueError as exc:
            raise PaperPassError("PaperPass 上游返回格式异常") from exc
        if not isinstance(payload, dict):
            raise PaperPassError("PaperPass 上游返回格式异常")
        # 统一错误码判断
        code = payload.get("code")
        if code is not None and str(code) not in ("0", "200", "success", "OK", "ok"):
            msg = str(payload.get("message") or payload.get("msg") or "上游返回错误")[:100]
            raise PaperPassError(f"PaperPass 上游错误：{msg}")
        return payload

    def submitTask(self, text: str, fileName: str, wordCount: int) -> dict:
        path = self.endpoints["submit"]
        payload = self._request(
            "POST",
            path,
            json_body={"text": text, "fileName": fileName, "wordCount": int(wordCount)},
        )
        task_id = _deep_find(payload, ("task_id", "taskId", "taskID", "id"))
        if not task_id:
            raise PaperPassError("PaperPass 上游未返回任务编号")
        return {"taskId": str(task_id), "status": _normalize_status(_deep_find(payload, ("status", "state")))}

    def queryTask(self, taskId: str) -> dict:
        path = self.endpoints["query"].format(task_id=taskId)
        payload = self._request("GET", path)
        status = _normalize_status(_deep_find(payload, ("status", "state", "phase")))
        progress_raw = _to_float(_deep_find(payload, ("progress", "percent", "percentage")))
        progress = 100 if status == "completed" else int(max(0, min(100, progress_raw or 0)))
        error = _deep_find(payload, ("error", "error_message", "message", "fail_reason"))
        return {
            "taskId": taskId,
            "status": status,
            "progress": progress,
            "error": str(error)[:100] if error and status == "failed" else None,
        }

    def getReport(self, taskId: str) -> dict:
        path = self.endpoints["report"].format(task_id=taskId)
        payload = self._request("GET", path)
        return self.normalize_report(payload, taskId)

    def normalize_report(self, payload: dict, task_id: str) -> dict:
        similarity = _to_percentage(_deep_find(payload, ("similarity", "similarity_rate", "similarityRate", "total_similarity", "rate", "total_rate")))
        citation_rate = _to_percentage(_deep_find(payload, ("citation_rate", "citationRate", "quote_rate", "citation")))
        raw_fragments = _deep_find(payload, ("fragments", "matches", "items", "similar_list", "details"))
        if not isinstance(raw_fragments, list):
            raw_fragments = []

        fragments: list[dict] = []
        for idx, item in enumerate(raw_fragments[:80], start=1):
            if isinstance(item, str):
                item = {"text": item}
            if not isinstance(item, dict):
                continue
            excerpt = str(item.get("excerpt") or item.get("text") or item.get("content") or item.get("snippet") or "").strip()
            if not excerpt:
                continue
            excerpt = excerpt[:260]
            matched = str(item.get("matched_text") or item.get("matchedText") or item.get("match") or item.get("highlight") or "").strip()
            if matched:
                pos = excerpt.find(matched[:40])
                if pos >= 0:
                    h_start = pos
                    h_end = min(len(excerpt), pos + len(matched))
                else:
                    h_start, h_end = 0, len(excerpt)
            else:
                h_start, h_end = 0, len(excerpt)
            source_title = str(
                item.get("source")
                or item.get("source_title")
                or item.get("sourceTitle")
                or item.get("title")
                or "PaperPass 公共库来源"
            )[:120]
            frag = {
                "id": f"pp-frag-{idx}",
                "excerpt": excerpt,
                "matchStart": h_start,
                "matchEnd": h_end,
                "matchedChars": int(_to_float(item.get("matched_chars") or item.get("length")) or max(1, h_end - h_start)),
                "sourceTitle": source_title,
                "sourceType": "paperpass",
                "sourceId": str(item.get("source_id") or item.get("sourceId") or f"pp-source-{idx}"),
            }
            url = _safe_url(item.get("url") or item.get("source_url") or item.get("sourceUrl"))
            if url:
                frag["sourceUrl"] = url
            fragments.append(frag)

        raw_sources = _deep_find(payload, ("sources", "source_list", "references"))
        sources: list[dict] = []
        if isinstance(raw_sources, list):
            for idx, item in enumerate(raw_sources[:60], start=1):
                if isinstance(item, str):
                    item = {"title": item}
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title") or item.get("name") or item.get("source") or "PaperPass 来源")[:120]
                entry = {
                    "id": str(item.get("id") or f"pp-source-{idx}"),
                    "title": title,
                    "sourceType": "paperpass",
                    "similarity": _to_percentage(item.get("similarity") or item.get("rate")),
                    "matchedChars": int(_to_float(item.get("matched_chars") or item.get("matchedChars")) or 0),
                    "fragmentCount": int(_to_float(item.get("fragment_count")) or 0),
                }
                url = _safe_url(item.get("url"))
                if url:
                    entry["url"] = url
                sources.append(entry)
        if not sources and fragments:
            by_title: dict[str, dict] = {}
            for frag in fragments:
                t = frag["sourceTitle"]
                e = by_title.setdefault(
                    t,
                    {"id": frag["sourceId"], "title": t, "sourceType": "paperpass", "similarity": 0.0, "matchedChars": 0, "fragmentCount": 0},
                )
                e["matchedChars"] += frag["matchedChars"]
                e["fragmentCount"] += 1
                if frag.get("sourceUrl"):
                    e["url"] = frag["sourceUrl"]
            sources = sorted(by_title.values(), key=lambda x: x["matchedChars"], reverse=True)

        return {
            "provider": "paperpass",
            "providerMode": "http",
            "providerModeLabel": "PaperPass 上游 API",
            "status": "completed",
            "similarity": similarity,
            "citationRate": citation_rate,
            "fragments": fragments,
            "sources": sources,
            "note": "检测结果来自 PaperPass 上游 API，具体指标口径以 PaperPass 官方报告为准。",
            "disclaimer": "PaperPass 是否留存提交内容以其官方协议为准；本站不保存论文原文与完整检测文本。",
            "upstreamTaskId": task_id,
        }

    def getBalance(self) -> dict:
        payload = self._request("GET", self.endpoints["balance"])
        val = _deep_find(payload, ("balance", "amount", "remaining", "remain", "available_balance", "money"))
        num = _to_float(val)
        if num is None:
            raise PaperPassError("PaperPass 余额返回格式异常")
        return {"balance": round(num, 2), "currency": str(_deep_find(payload, ("currency", "unit")) or "CNY")[:8], "available": True, "mode": "http"}

    def run_check(self, text: str, fileName: str, wordCount: int) -> dict:
        submitted = self.submitTask(text, fileName, wordCount)
        task_id = submitted["taskId"]
        deadline = time.monotonic() + self.poll_timeout
        while True:
            status = self.queryTask(task_id)
            if status["status"] == "completed":
                break
            if status["status"] == "failed":
                raise PaperPassError("PaperPass 检测失败：" + (status.get("error") or "上游返回失败状态")[:80])
            if time.monotonic() >= deadline:
                raise PaperPassError("PaperPass 检测超时，请稍后重试")
            self.sleep_fn(self.poll_interval)
        report = self.getReport(task_id)
        report["taskId"] = task_id
        return report


def build_paperpass_provider(
    mode: str | None = None,
    *,
    api_url: str | None = None,
    api_token: str | None = None,
    endpoints: dict | None = None,
    timeout: float = 15.0,
    poll_interval: float = 1.0,
    poll_timeout: float = 45.0,
    transport: httpx.BaseTransport | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> PaperPassProvider:
    selected = (mode or os.getenv("PAPERFORGE_PAPERPASS_MODE", "mock")).strip().lower()
    if selected == "mock":
        return MockPaperPassProvider()
    if selected in ("http", "real", "paperpass"):
        base = (api_url if api_url is not None else os.getenv("PAPERFORGE_PAPERPASS_API_URL", "")).strip()
        token = (api_token if api_token is not None else os.getenv("PAPERFORGE_PAPERPASS_API_TOKEN", "")).strip()
        env_endpoints = None
        if endpoints is None and os.getenv("PAPERFORGE_PAPERPASS_ENDPOINTS_JSON"):
            try:
                env_endpoints = json.loads(os.environ["PAPERFORGE_PAPERPASS_ENDPOINTS_JSON"])
            except ValueError:
                env_endpoints = None
        return PaperPassClient(
            base,
            token,
            timeout=timeout,
            endpoints=endpoints or env_endpoints,
            poll_interval=poll_interval,
            poll_timeout=poll_timeout,
            transport=transport,
            sleep_fn=sleep_fn,
        )
    raise PaperPassError(f"不支持的 PaperPass 模式：{selected}")


def assert_no_cnki(name: str) -> None:
    if "知网" in (name or "") or "cnki" in (name or "").lower():
        raise PaperPassError("平台不接入知网或任何声称知网 API 的渠道")