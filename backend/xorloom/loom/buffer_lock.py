"""双织机同缓冲争用 — 内存闸（不写正式）。"""

from __future__ import annotations

from dataclasses import dataclass, field

from xorloom import db


@dataclass
class BufferLease:
    token: str
    loom_id: int
    holder: str


class BufferRegistry:
    def __init__(self) -> None:
        self._leases: dict[str, BufferLease] = {}

    def try_acquire(self, token: str, loom_id: int, holder: str) -> tuple[bool, str]:
        if token in self._leases:
            other = self._leases[token]
            if other.loom_id != loom_id:
                return False, "loom_contention"
            return True, "same_loom_refresh"
        self._leases[token] = BufferLease(token=token, loom_id=loom_id, holder=holder)
        return True, "acquired"

    def release(self, token: str, loom_id: int) -> bool:
        lease = self._leases.get(token)
        if not lease or lease.loom_id != loom_id:
            return False
        del self._leases[token]
        return True

    def snapshot(self) -> list[dict]:
        return [
            {"token": l.token, "loom_id": l.loom_id, "holder": l.holder} for l in self._leases.values()
        ]


registry = BufferRegistry()


def active_loom_sessions() -> list[dict]:
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id, loom_name, buffer_token, active, started_at FROM loom_sessions WHERE active=1"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()