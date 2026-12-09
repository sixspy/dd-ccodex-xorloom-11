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


def build_trace_from_feed(feed_id: int) -> dict[str, Any]:
    conn = db.connect()
    try:
        row = conn.execute("SELECT raw_hex FROM comb_feeds WHERE id=?", (feed_id,)).fetchone()
        if not row:
            return {"ok": False, "error": "feed_missing"}
        raw = hex_to_bytes(row["raw_hex"])
        parsed = parse_comb_buffer(raw)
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
        conn.execute(
            "INSERT INTO cut_traces(feed_id, tooth_count, spindle_id, summary_json, preview_ok) VALUES (?,?,?,?,?)",
            (
                feed_id,
                len(parsed.teeth),
                summary["header"]["spindle_id"] or 0,
                json.dumps(summary, ensure_ascii=False),
                1 if parsed.ok else 0,
            ),
        )
        conn.commit()
        return {"ok": True, "summary": summary}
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