"""梳状块投喂服务。"""

from __future__ import annotations

from typing import Any

from xorloom.comb.parser import parse_comb_buffer
from xorloom.loom.padding_case import run_padding_case
from xorloom.scrap.box_service import box_scrap
from xorloom.spindle.trace_service import build_trace_from_feed, hex_to_bytes, store_feed


def ingest_hex_label(
    label: str,
    raw_hex: str,
    *,
    loom_id: int | None = None,
    buffer_token: str | None = None,
    shift_id: str | None = None,
    block_id: str | None = None,
) -> dict[str, Any]:
    raw = hex_to_bytes(raw_hex)

    # xorloom-11 主链：对齐填充谎称 → 同源裁决（甲路径：游标停住、正式零增）。
    # 非 padding_lie 流返回 None，继续走常规投喂/解析/归档。
    case_result = run_padding_case(
        raw,
        label=label,
        shift_id=shift_id,
        block_id=block_id,
        loom_id=loom_id,
        buffer_token=buffer_token,
    )
    if case_result is not None:
        return {
            "feed_id": case_result["feed_id"],
            "bytes": len(raw),
            "parse_ok": False,
            "scrap_reasons": case_result["scrap_reasons"],
            "trace": case_result["trace"],
            "padding_case": case_result["padding_case"],
            "surfaces": case_result["surfaces"],
            "deduplicated": bool(case_result.get("deduplicated")),
        }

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
