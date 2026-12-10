"""切削迹预览 — 梳状块解析摘要。"""

from __future__ import annotations

import json
from typing import Any

from xorloom import db
from xorloom.comb.parser import parse_comb_buffer
from xorloom.comb.tooth_dictionary import label_for_tooth, spindle_profile


def hex_to_bytes(raw_hex: str) -> bytes:
    cleaned = raw_hex.strip().replace(" ", "").replace("\n", "")
    if cleaned.startswith("0x"):
        cleaned = cleaned[2:]
    return bytes.fromhex(cleaned)


def store_feed(label: str, raw: bytes) -> int:
    conn = db.connect()
    try:
        cur = conn.execute(
            "INSERT INTO comb_feeds(label, raw_hex, byte_len) VALUES (?,?,?)",
            (label, raw.hex(), len(raw)),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def build_trace_from_feed(feed_id: int, verdict: Any | None = None) -> dict[str, Any]:
    conn = db.connect()
    try:
        row = conn.execute("SELECT raw_hex FROM comb_feeds WHERE id=?", (feed_id,)).fetchone()
        if not row:
            return {"ok": False, "error": "feed_missing"}
        raw = hex_to_bytes(row["raw_hex"])
        parsed = parse_comb_buffer(raw)
        if verdict is None:
            from xorloom.comb.padding_lie import adjudicate_padding_lie

            verdict = adjudicate_padding_lie(raw)

        if verdict is not None and verdict.valid_header:
            teeth = [t.to_dict() for t in verdict.confirmed_teeth]
            for t in teeth:
                t["tooth_label"] = label_for_tooth(t.get("tooth_no") or 0)
            scrap_reasons = list(dict.fromkeys([*parsed.scrap_reasons, *verdict.scrap_reasons]))
            verdict_dict = verdict.to_dict()
            summary = {
                "feed_id": feed_id,
                "header": {
                    "version": verdict.version,
                    "block_width": verdict.block_width,
                    "spindle_id": verdict.spindle_id,
                    "spindle_profile": spindle_profile(verdict.spindle_id)
                    if verdict.spindle_id is not None
                    else None,
                },
                # 仅包含权威游标确认的真实齿；谎称块不进入 teeth（不画成真实切削）。
                "teeth": teeth,
                "scrap_reasons": scrap_reasons,
                "trailing_garbage_len": len(parsed.trailing_garbage),
                "parse_ok": bool(parsed.ok and not verdict.has_lie),
                # ---- xorloom-11 同源裁决（预览页/废块匣/正式册共用） ----
                "padding_lie_verdict": verdict_dict,
                "padding_lies": verdict_dict["lies"],
                "segments": verdict_dict["segments"],
                "cursor": verdict_dict["cursor"],
                "inventory_teeth": verdict_dict["inventory_teeth"],
                "shift_id": verdict.shift_id,
                "block_id": verdict.block_id,
                "padding_excluded_length": verdict.padding_excluded_length,
                "confirmed_cut_length": verdict.confirmed_cut_length,
                "resolution": "path_a_cursor_hold_formal_zero",
                "formal_blocks_added": 0,
                "formal_cut_length_added": 0,
            }
            tooth_count = len(teeth)
            spindle_id = verdict.spindle_id or 0
            preview_ok = 1 if summary["parse_ok"] else 0
        else:
            teeth = [
                {
                    "index": t.index,
                    "cut_seq": t.cut_seq,
                    "tooth_no": t.tooth_no,
                    "payload_decl_len": t.payload_decl_len,
                    "payload_preview": t.payload[:24].decode("latin-1", errors="replace"),
                    "tooth_label": label_for_tooth(t.tooth_no),
                    "parity_ok": t.parity_ok,
                    "offset": t.offset,
                }
                for t in parsed.teeth
            ]
            summary = {
                "feed_id": feed_id,
                "header": {
                    "version": parsed.header.version if parsed.header else None,
                    "block_width": parsed.header.block_width if parsed.header else None,
                    "spindle_id": parsed.header.spindle_id if parsed.header else None,
                    "spindle_profile": spindle_profile(parsed.header.spindle_id)
                    if parsed.header
                    else None,
                },
                "teeth": teeth,
                "scrap_reasons": parsed.scrap_reasons,
                "trailing_garbage_len": len(parsed.trailing_garbage),
                "parse_ok": parsed.ok,
            }
            tooth_count = len(parsed.teeth)
            spindle_id = summary["header"]["spindle_id"] or 0
            preview_ok = 1 if parsed.ok else 0
        cur = conn.execute(
            "INSERT INTO cut_traces(feed_id, tooth_count, spindle_id, summary_json, preview_ok) VALUES (?,?,?,?,?)",
            (
                feed_id,
                tooth_count,
                spindle_id,
                json.dumps(summary, ensure_ascii=False),
                preview_ok,
            ),
        )
        conn.commit()
        return {"ok": True, "trace_id": int(cur.lastrowid), "summary": summary}
    finally:
        conn.close()


def list_traces(limit: int = 50) -> list[dict[str, Any]]:
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id, feed_id, tooth_count, spindle_id, summary_json, preview_ok, created_at "
            "FROM cut_traces ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            out.append(
                {
                    "id": r["id"],
                    "feed_id": r["feed_id"],
                    "tooth_count": r["tooth_count"],
                    "spindle_id": r["spindle_id"],
                    "preview_ok": bool(r["preview_ok"]),
                    "created_at": r["created_at"],
                    "summary": json.loads(r["summary_json"]),
                }
            )
        return out
    finally:
        conn.close()


def trace_detail(trace_id: int) -> dict[str, Any] | None:
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT id, feed_id, tooth_count, spindle_id, summary_json, preview_ok, created_at "
            "FROM cut_traces WHERE id=?",
            (trace_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "id": row["id"],
            "feed_id": row["feed_id"],
            "tooth_count": row["tooth_count"],
            "spindle_id": row["spindle_id"],
            "preview_ok": bool(row["preview_ok"]),
            "created_at": row["created_at"],
            "summary": json.loads(row["summary_json"]),
        }
    finally:
        conn.close()