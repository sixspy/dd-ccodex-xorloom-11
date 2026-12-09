"""梳状块投喂服务。"""

from __future__ import annotations

from typing import Any

from xorloom.comb.parser import parse_comb_buffer
from xorloom.scrap.box_service import box_scrap
from xorloom.spindle.trace_service import build_trace_from_feed, hex_to_bytes, store_feed


def ingest_hex_label(label: str, raw_hex: str) -> dict[str, Any]:
    raw = hex_to_bytes(raw_hex)
    feed_id = store_feed(label, raw)
    parsed = parse_comb_buffer(raw)
    if parsed.scrap_reasons:
        for reason in set(parsed.scrap_reasons):
            box_scrap(feed_id, reason, detail=label)
    trace = build_trace_from_feed(feed_id)
    return {
        "feed_id": feed_id,
        "bytes": len(raw),
        "parse_ok": parsed.ok,
        "scrap_reasons": parsed.scrap_reasons,
        "trace": trace,
    }


def list_feeds(limit: int = 40) -> list[dict[str, Any]]:
    from xorloom import db

    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id, label, byte_len, created_at FROM comb_feeds ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()