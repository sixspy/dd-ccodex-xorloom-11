"""温升内存板 — XOR _lane _digest 与齐套绿。"""

from __future__ import annotations

from typing import Any

from xorloom import db
from xorloom.comb.xor_lane import xor_lane_over_buffer


def sample_memory(loom_id: int, mem_kb: int, threshold_kb: int, chunks: list[bytes]) -> dict[str, Any]:
    digest = xor_lane_over_buffer(chunks)
    kit_green = 1 if mem_kb <= threshold_kb else 0
    conn = db.connect()
    try:
        cur = conn.execute(
            "INSERT INTO thermal_samples(loom_id, mem_kb, threshold_kb, xor_digest_hex, kit_green) "
            "VALUES (?,?,?,?,?)",
            (loom_id, mem_kb, threshold_kb, digest.hex(), kit_green),
        )
        conn.commit()
        return {
            "id": cur.lastrowid,
            "loom_id": loom_id,
            "mem_kb": mem_kb,
            "threshold_kb": threshold_kb,
            "kit_green": bool(kit_green),
            "xor_digest_hex": digest.hex(),
        }
    finally:
        conn.close()


def board_rows(limit: int = 60) -> list[dict[str, Any]]:
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id, loom_id, mem_kb, threshold_kb, xor_digest_hex, kit_green, sampled_at "
            "FROM thermal_samples ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def latest_kit_status(loom_id: int) -> dict[str, Any] | None:
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT mem_kb, threshold_kb, kit_green, sampled_at FROM thermal_samples "
            "WHERE loom_id=? ORDER BY id DESC LIMIT 1",
            (loom_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()