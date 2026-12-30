"""PaperForge 测试工具：兼容当前 Windows 沙箱（loopback socketpair 被拦截）的测试事件循环。"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from paperforge.platform.app import create_app
from paperforge.platform.settings import Settings


class Clock:
    def __init__(self, start: float = 1000.0):
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


if sys.platform == "win32":
    import _overlapped
    import asyncio.windows_events as _we

    class _DummyPipe:
        def __init__(self):
            self.fd = os.open(os.devnull, os.O_WRONLY)

        def fileno(self):
            return self.fd

        def setblocking(self, flag):
            pass

        def send(self, b):
            return len(b)

        def close(self):
            try:
                os.close(self.fd)
            except OSError:
                pass

    class TestProactorLoop(_we.ProactorEventLoop):
        """不依赖本地回环 socketpair 的 Proactor 事件循环（仅测试使用）。"""

        def _make_self_pipe(self):
            self._ssock = _DummyPipe()
            self._csock = _DummyPipe()
            self._internal_fds += 1
            self._wakeup_ov = _overlapped.Overlapped(0)

        def _write_to_self(self):
            p = getattr(self, "_proactor", None)
            if p is not None and getattr(p, "_iocp", None):
                try:
                    _overlapped.PostQueuedCompletionStatus(p._iocp, 0, 0, self._wakeup_ov.address)
                except Exception:
                    pass

        def _loop_self_reading(self, f=None):
            pass

        def _close_self_pipe(self):
            self._ssock.close()
            self._csock.close()
            self._ssock = None
            self._csock = None
else:  # pragma: no cover - 非 Windows
    TestProactorLoop = None


def run_async(coro):
    """在当前线程运行协程；Windows 使用不依赖 socketpair 的 Proactor 事件循环。"""
    loop = TestProactorLoop() if TestProactorLoop is not None else asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        try:
            pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
            for t in pending:
                t.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        except Exception:
            pass
        asyncio.set_event_loop(None)
        loop.close()


@asynccontextmanager
async def api_client(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://paperforge.test", timeout=20.0) as client:
        yield client


async def register(client, email="u1@test.local", password="Passw0rd!", name="测试用户") -> dict:
    r = await client.post("/api/auth/register", json={"email": email, "password": password, "name": name})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


async def login(client, email, password) -> dict:
    r = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


class FakeAcademic:
    def __init__(self, status: str = "ok", similarity: float = 0.0, fragments: list | None = None, sources: list | None = None, error: str | None = None):
        self.status = status
        self.similarity = similarity
        self.fragments = fragments or []
        self.sources = sources or []
        self.error = error
        self.calls: list[dict] = []

    def combined_check(self, text, *, title_hint="", **kwargs):
        self.calls.append({"text": text, "title_hint": title_hint})
        res = {
            "status": self.status,
            "provider": "academic_sources",
            "providerLabel": "Fake Academic",
            "similarity": self.similarity,
            "matchedChars": int(len(text) * self.similarity / 100.0),
            "totalChars": len(text),
            "citationRate": 0.0,
            "fragments": list(self.fragments),
            "sources": list(self.sources),
            "recordCount": len(self.sources),
            "providerStatuses": {"fake": {"status": "ok", "count": len(self.sources)}},
            "note": "fake academic",
            "disclaimer": "fake",
        }
        if self.error:
            res["error"] = self.error
        return res


class FakePaperPass:
    provider_mode = "mock"

    def __init__(self, *, fail: bool = False, similarity: float = 12.5, fragments: list | None = None, error: str = "PaperPass 上游超时"):
        self.fail = fail
        self.similarity = similarity
        self.fragments = fragments if fragments is not None else []
        self.error = error
        self.calls = 0

    def run_check(self, text, fileName, wordCount):
        self.calls += 1
        if self.fail:
            raise RuntimeError(self.error)
        return {
            "status": "completed",
            "provider": "paperpass_mock",
            "providerLabel": "PaperPass 公共库（演示）",
            "providerMode": "mock",
            "providerModeLabel": "演示模式（非真实 PaperPass）",
            "similarity": self.similarity,
            "matchedChars": int(len(text) * self.similarity / 100.0),
            "totalChars": len(text),
            "citationRate": 0.0,
            "fragments": list(self.fragments),
            "sources": [],
            "note": "fake paperpass",
        }


class FailingAcademic:
    def combined_check(self, text, *, title_hint="", **kwargs):
        return {"status": "failed", "error": "公开学术源全部超时", "sources": [], "fragments": []}


def make_bundle(tmp_path: Path, *, clock: Clock | None = None, **app_kwargs) -> SimpleNamespace:
    clock = clock or Clock()
    data_dir = Path(tmp_path) / "var"
    data_dir.mkdir(parents=True, exist_ok=True)
    overrides = {
        "data_dir": str(data_dir),
        "database_url": f"sqlite:///{(data_dir / 'paperforge.db').as_posix()}",
        "secret_key": "unit-test-secret-key-0123456789abcdef",
        "admin_email": "admin@test.local",
        "admin_password": "Admin@123456",
        "admin_name": "平台管理员",
        "testing": True,
        "mock_pay_secret": "mock-pay-secret-for-test",
        "serve_web": True,
    }
    overrides.update(app_kwargs.pop("settings_overrides", {}))
    settings = Settings.from_env(overrides=overrides)
    app = create_app(settings, cache_clock=clock, **app_kwargs)
    return SimpleNamespace(app=app, settings=settings, clock=clock, data_dir=data_dir, db_url=settings.database_url)


def shutdown_app(app) -> None:
    state = getattr(app.state, "pf", None)
    if state is None:
        return
    try:
        state.stop_event.set()
    except Exception:
        pass
    try:
        state.executor.shutdown(wait=True, cancel_futures=False)
    except Exception:
        pass
    try:
        state.db.engine.dispose()
    except Exception:
        pass
    try:
        state.gateway.close()
    except Exception:
        pass