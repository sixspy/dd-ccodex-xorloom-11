"""织造日志 — 半写恢复占位。"""

from __future__ import annotations

from typing import Any

from xorloom import db


def append_log(loom_id: int, block_no: int, half_write: bool = False, note: str | None = None) -> int:
    conn = db.connect()
    try:
        cur = conn.execute(
            "INSERT INTO weave_logs(loom_id, block_no, half_write, note) VALUES (?,?,?,?)",
            (loom_id, block_no, 1 if half_write else 0, note),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def mark_recovered(log_id: int) -> bool:
    conn = db.connect()
    try:
        cur = conn.execute(
            "UPDATE weave_logs SET recovered=1 WHERE id=? AND half_write=1",
            (log_id,),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def list_logs(loom_id: int | None = None, limit: int = 50) -> list[dict[str, Any]]:
    conn = db.connect()
    try:
        if loom_id is None:
            rows = conn.execute(
                "SELECT id, loom_id, block_no, half_write, recovered, note, logged_at "
                "FROM weave_logs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, loom_id, block_no, half_write, recovered, note, logged_at "
                "FROM weave_logs WHERE loom_id=? ORDER BY id DESC LIMIT ?",
                (loom_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()