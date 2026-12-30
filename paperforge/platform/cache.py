"""进程内临时缓存（带 TTL），用于保存待支付/排队任务的内存文本。

隐私要点：缓存只存在内存中，过期自动清理；不写磁盘/对象存储；服务重启即清空。
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class _Entry:
    expires_at: float
    payload: Any


class TTLCache:
    def __init__(self, clock: Callable[[], float] | None = None):
        self._clock = clock or time.monotonic
        self._data: dict[str, _Entry] = {}
        self._lock = threading.RLock()
        self.purged_total = 0

    def put(self, key: str, payload: Any, ttl_seconds: float) -> None:
        ttl = max(0.05, float(ttl_seconds))
        with self._lock:
            self._data[key] = _Entry(expires_at=self._clock() + ttl, payload=payload)
            self._purge_locked()

    def get(self, key: str) -> Any | None:
        now = self._clock()
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            if entry.expires_at <= now:
                self._data.pop(key, None)
                self.purged_total += 1
                return None
            return entry.payload

    def delete(self, key: str) -> bool:
        with self._lock:
            return self._data.pop(key, None) is not None

    def purge_expired(self) -> int:
        now = self._clock()
        with self._lock:
            expired = [k for k, v in self._data.items() if v.expires_at <= now]
            for k in expired:
                self._data.pop(k, None)
            self.purged_total += len(expired)
            return len(expired)

    def _purge_locked(self) -> None:
        now = self._clock()
        expired = [k for k, v in self._data.items() if v.expires_at <= now]
        for k in expired:
            self._data.pop(k, None)
        self.purged_total += len(expired)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __len__(self) -> int:
        with self._lock:
            return sum(1 for v in self._data.values() if v.expires_at > self._clock())

    def keys(self) -> list[str]:
        self.purge_expired()
        with self._lock:
            return list(self._data.keys())

    def stats(self) -> dict:
        with self._lock:
            active = sum(1 for v in self._data.values() if v.expires_at > self._clock())
            return {"activeEntries": active, "purgedTotal": self.purged_total}