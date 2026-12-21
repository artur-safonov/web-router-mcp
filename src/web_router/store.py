from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

USAGE_MAX_BYTES = 5 * 1024 * 1024


class Store:
    """SQLite cache, provider cooldowns and a JSONL usage log shared by all sessions."""

    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = data_dir / "router.sqlite3"
        self.usage_path = data_dir / "usage.jsonl"
        with self._conn() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute(
                "CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT NOT NULL, expires REAL NOT NULL)"
            )
            c.execute(
                "CREATE TABLE IF NOT EXISTS cooldown (provider TEXT PRIMARY KEY, until REAL NOT NULL, reason TEXT)"
            )
            c.execute("CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT)")

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _key(kind: str, payload: dict[str, Any]) -> str:
        raw = kind + "|" + json.dumps(payload, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def cache_get(self, kind: str, payload: dict[str, Any]) -> Any | None:
        key = self._key(kind, payload)
        with self._conn() as c:
            row = c.execute("SELECT value, expires FROM cache WHERE key = ?", (key,)).fetchone()
        if not row or row[1] < time.time():
            return None
        return json.loads(row[0])

    def cache_put(self, kind: str, payload: dict[str, Any], value: Any, ttl: float) -> None:
        key = self._key(kind, payload)
        now = time.time()
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO cache (key, value, expires) VALUES (?, ?, ?)",
                (key, json.dumps(value, ensure_ascii=False), now + ttl),
            )
            c.execute("DELETE FROM cache WHERE expires < ?", (now,))

    def cooldown_get(self, provider: str) -> tuple[float, str] | None:
        with self._conn() as c:
            row = c.execute("SELECT until, reason FROM cooldown WHERE provider = ?", (provider,)).fetchone()
        if not row or row[0] < time.time():
            return None
        return float(row[0]), str(row[1] or "")

    def cooldown_set(self, provider: str, seconds: float, reason: str) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO cooldown (provider, until, reason) VALUES (?, ?, ?)",
                (provider, time.time() + seconds, reason[:300]),
            )

    def cooldown_clear(self, provider: str | None = None) -> None:
        with self._conn() as c:
            if provider:
                c.execute("DELETE FROM cooldown WHERE provider = ?", (provider,))
            else:
                c.execute("DELETE FROM cooldown")

    def kv_get(self, key: str) -> str | None:
        with self._conn() as c:
            row = c.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def kv_set(self, key: str, value: str) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", (key, value))

    def log_usage(self, record: dict[str, Any]) -> None:
        record = {"ts": round(time.time(), 3), **record}
        try:
            if self.usage_path.exists() and self.usage_path.stat().st_size > USAGE_MAX_BYTES:
                self.usage_path.replace(self.usage_path.with_suffix(".1.jsonl"))
            with self.usage_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def usage_summary(self, since_seconds: float = 86400) -> dict[str, Any]:
        cutoff = time.time() - since_seconds
        calls: dict[str, int] = {}
        served: dict[str, int] = {}
        if not self.usage_path.exists():
            return {"calls": calls, "served_by": served}
        with self.usage_path.open(encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("ts", 0) < cutoff:
                    continue
                if rec.get("event") == "attempt":
                    calls[rec.get("provider", "?")] = calls.get(rec.get("provider", "?"), 0) + 1
                elif rec.get("event") == "served":
                    name = f"{rec.get('op')}:{rec.get('provider')}"
                    served[name] = served.get(name, 0) + 1
        return {"calls": calls, "served_by": served}

