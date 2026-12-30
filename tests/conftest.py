from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import Clock, make_bundle, shutdown_app  # noqa: E402


@pytest.fixture
def bundles(tmp_path):
    """每个测试可创建多个独立 PaperForge 应用；测试结束统一关闭线程池与数据库连接。"""
    created = []

    def _make(*, subdir: str = "a", clock: Clock | None = None, **kwargs):
        d = tmp_path / subdir
        d.mkdir(parents=True, exist_ok=True)
        b = make_bundle(d, clock=clock, **kwargs)
        created.append(b.app)
        return b

    yield _make
    for app in created:
        shutdown_app(app)


@pytest.fixture
def bundle(bundles):
    return bundles(subdir="main")