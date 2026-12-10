"""xorloom-11 主链服务：对齐填充谎称 → 同源裁决 → 五页一致落账。

单一结局（甲路径）：

* 谎称的对齐填充不得带动游标跳步 —— 裁决引擎的 ``padding_net_advance`` 恒 0，
  权威游标在跳步前位置停住；
* 谎称字节隔离进废块匣 —— 每个谎称块落一条带完整坐标的 ``padding_lie`` 废块；
* 正式切削册零增 —— 本服务绝不写 ``formal_cuts``，填充长度永不入账；
* 同一谎称源（同字节 ``source_key``）并发双请求只裁决/落账一次，第二个请求
  复用同源结果（去重），从根上杜绝“两台织机同用一段谎称填充、正式块两段都在”。

所有页面（投喂 / 预览 / 废块匣 / 正式册 / 温升板）都从这一份裁决结果取数。
"""

from __future__ import annotations

import hashlib
import json
import threading
from typing import Any

from xorloom import db
from xorloom.comb.parser import parse_comb_buffer
from xorloom.comb.padding_lie import (
    REASON_PADDING_LIE,
    PaddingLieVerdict,
    adjudicate_padding_lie,
)
from xorloom.loom import buffer_lock
from xorloom.scrap.box_service import box_scrap
from xorloom.spindle.trace_service import build_trace_from_feed, store_feed

# 全局串行闸：只保护“同源案例检查-创建”临界区（裁决本身在锁外并行）。
# 不用按源键的锁字典，避免填充风暴下键无限增长导致进程内存上涨。
_CASE_LOCK = threading.Lock()


def source_key_for(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _row_to_case(row: Any) -> dict[str, Any]:
    data = dict(row)
    try:
        data["verdict"] = json.loads(data.pop("verdict_json") or "{}")
    except json.JSONDecodeError:
        data["verdict"] = {}
    data["deduplicated"] = bool(data.get("deduplicated"))
    return data


def fetch_case_by_key(source_key: str) -> dict[str, Any] | None:
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT id, source_key, shift_id, block_id, feed_id, trace_id, verdict_json, "
            "pad_len, cursor_before, cursor_after, declared_len, loom_id, deduplicated, status, created_at "
            "FROM padding_lie_cases WHERE source_key=?",
            (source_key,),
        ).fetchone()
        return _row_to_case(row) if row else None
    finally:
        conn.close()


def list_cases(limit: int = 50) -> list[dict[str, Any]]:
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id, source_key, shift_id, block_id, feed_id, trace_id, pad_len, "
            "cursor_before, cursor_after, declared_len, loom_id, deduplicated, status, created_at "
            "FROM padding_lie_cases ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _formal_total() -> int:
    conn = db.connect()
    try:
        return int(conn.execute("SELECT COUNT(*) AS c FROM formal_cuts").fetchone()["c"])
    finally:
        conn.close()


def _scrap_ids_for_feed(feed_id: int) -> list[int]:
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id FROM scrap_blocks WHERE feed_id=? AND reason_code=?",
            (feed_id, REASON_PADDING_LIE),
        ).fetchall()
        return [int(r["id"]) for r in rows]
    finally:
        conn.close()


def _contention_observe(buffer_token: str | None, loom_id: int | None, label: str) -> dict[str, Any]:
    """接入第 13 刀的同缓冲争用闸做观察/留痕；争用不改变甲路径零正式入账。"""
    if not buffer_token:
        return {"observed": False}
    lid = int(loom_id or 1)
    ok, reason = buffer_lock.registry.try_acquire(buffer_token, lid, label or f"loom-{lid}")
    return {
        "observed": True,
        "buffer_token": buffer_token,
        "loom_id": lid,
        "lease_ok": bool(ok),
        "lease_reason": reason,
        "loom_contention": reason == "loom_contention",
        "registry_snapshot": buffer_lock.registry.snapshot(),
    }


def _lie_detail(verdict: PaddingLieVerdict, lie: Any, source_key: str, label: str) -> dict[str, Any]:
    return {
        "kind": "xorloom-11-padding-lie",
        "case_no": "xorloom-11",
        "shift": verdict.shift_id,
        "block": verdict.block_id,
        "source_key": source_key,
        "label": label,
        "tooth_no": lie.tooth_no,
        "pad_len": lie.pad_len,
        "cursor_before": lie.cursor_before,
        "cursor_after_hold": verdict.cursor_after,
        "declared_len": lie.declared_len,
        "frame_room": lie.payload_room,
        "naive_cursor_after": lie.naive_cursor_after,
        "padding_net_advance": lie.padding_net_advance,
        "skipped_tooth_nos": lie.skipped_tooth_nos,
        "lie_signals": lie.lie_signals,
        "segments": [s.to_dict() for s in lie.segments],
        "resolution": "path_a_cursor_hold_formal_zero",
    }


def _result_from_case(case: dict[str, Any], *, deduplicated: bool, contention: dict[str, Any] | None = None) -> dict[str, Any]:
    verdict_dict = case.get("verdict") or {}
    feed_id = case.get("feed_id")
    trace_id = case.get("trace_id")
    trace_envelope: dict[str, Any] = {"ok": True, "trace_id": trace_id, "summary": verdict_dict}
    if trace_id is not None:
        conn = db.connect()
        try:
            row = conn.execute("SELECT summary_json FROM cut_traces WHERE id=?", (trace_id,)).fetchone()
            if row and row["summary_json"]:
                trace_envelope = {"ok": True, "trace_id": trace_id, "summary": json.loads(row["summary_json"])}
        finally:
            conn.close()
    lie = (verdict_dict.get("lies") or [{}])[0]
    scrap_ids = _scrap_ids_for_feed(int(feed_id)) if feed_id is not None else []
    return {
        "feed_id": feed_id,
        "trace_id": trace_id,
        "case_id": case.get("id"),
        "source_key": case.get("source_key"),
        "deduplicated": deduplicated,
        "bytes": verdict_dict.get("byte_len"),
        "parse_ok": False,
        "scrap_reasons": verdict_dict.get("scrap_reasons", [REASON_PADDING_LIE]),
        "trace": trace_envelope,
        "verdict": verdict_dict,
        "padding_case": {
            "case_id": case.get("id"),
            "source_key": case.get("source_key"),
            "feed_id": feed_id,
            "trace_id": trace_id,
            "deduplicated": deduplicated,
            "shift_id": case.get("shift_id") or verdict_dict.get("shift_id"),
            "block_id": case.get("block_id") or verdict_dict.get("block_id"),
            "pad_len": case.get("pad_len") or lie.get("pad_len") or 0,
            "cursor_before": case.get("cursor_before") if case.get("cursor_before") is not None else lie.get("cursor_before"),
            "cursor_after": case.get("cursor_after") if case.get("cursor_after") is not None else verdict_dict.get("cursor", {}).get("cursor_after"),
            "padding_net_advance": 0,
            "naive_cursor_after": lie.get("naive_cursor_after"),
            "skipped_tooth_nos": lie.get("skipped_tooth_nos", []),
            "scrap_ids": scrap_ids,
            "contention": contention or {"observed": False},
            "resolution": "path_a_cursor_hold_formal_zero",
            "formal_blocks_added": 0,
        },
        "surfaces": {
            "feed": {"feed_id": feed_id, "label": None, "bytes": None},
            "trace": {
                "trace_id": trace_id,
                "preview_ok": 0,
                "confirmed_tooth_count": len(verdict_dict.get("confirmed_teeth") or []),
                "has_padding_lie": True,
            },
            "scrap": {"feed_id": feed_id, "padding_lie_scrap_ids": scrap_ids, "padding_lie_rows": len(scrap_ids)},
            "formal": {"added": 0, "total": _formal_total(), "note": "甲路径：谎称源不写正式切削册"},
            "heat": {"board_endpoint": "/api/heat/board", "storm_endpoint": "/api/heat/parse-storm"},
        },
    }


def run_padding_case(
    raw: bytes,
    *,
    label: str = "",
    shift_id: str | None = None,
    block_id: str | None = None,
    loom_id: int | None = None,
    buffer_token: str | None = None,
) -> dict[str, Any] | None:
    """对一段投喂字节执行 xorloom-11 主链。

    非 padding_lie 流返回 ``None``，调用方走常规投喂路径。
    同源并发安全：同 ``source_key`` 的并发调用只有一个创建案例，其余复用结果。
    """
    if not isinstance(raw, (bytes, bytearray)):
        raise TypeError("raw must be bytes")
    raw = bytes(raw)
    verdict = adjudicate_padding_lie(raw, shift_hint=shift_id, block_hint=block_id)
    if not verdict.has_lie:
        return None

    source_key = source_key_for(raw)
    with _CASE_LOCK:
        existing = fetch_case_by_key(source_key)
        if existing is not None:
            contention = _contention_observe(buffer_token, loom_id, label)
            result = _result_from_case(existing, deduplicated=True, contention=contention)
            result["padding_case"]["contention"] = contention
            return result

        primary = verdict.primary_lie()
        shift = verdict.shift_id or shift_id
        block = verdict.block_id or block_id
        # 仅当调用方显式给出双织机缓冲令牌时才接入 BufferRegistry 争用闸
        # （第 13 刀语义）。默认同源并发安全由 _CASE_LOCK + source_key UNIQUE
        # 保证；不为每个谎称源自动注册长期租约，避免填充风暴下进程内租约
        # 字典随源数量无限增长。
        contention = _contention_observe(buffer_token, loom_id, label)

        # 1) 投喂面：原始字节落 comb_feeds（五页共享的源记录）。
        feed_id = store_feed(label or f"xorloom-11/{shift or 'padding-lie'}", raw)

        # 2) 预览面：用同源裁决构建 cut_traces 摘要（红：preview_ok=0）。
        trace_env = build_trace_from_feed(feed_id, verdict=verdict)
        trace_id = int(trace_env["trace_id"])

        # 3) 废块匣：每个谎称块一条富坐标 padding_lie 谎称条；
        #    经典解析发现的其它原因照常归档（padding_lie 不重复落）。
        scrap_ids: list[int] = []
        lie_scrap_ids: list[int] = []
        classic = parse_comb_buffer(raw)
        for lie in verdict.lies:
            detail = _lie_detail(verdict, lie, source_key, label)
            sid = box_scrap(feed_id, REASON_PADDING_LIE, detail=json.dumps(detail, ensure_ascii=False))
            scrap_ids.append(sid)
            lie_scrap_ids.append(sid)
        for reason in dict.fromkeys(classic.scrap_reasons):
            if reason == REASON_PADDING_LIE:
                continue
            scrap_ids.append(box_scrap(feed_id, reason, detail=label or f"feed-{feed_id}"))

        # 4) 案例台账（source_key UNIQUE 是跨线程/跨进程的最终去重闸）。
        cursor_before = primary.cursor_before if primary else verdict.cursor_before
        cursor_after = verdict.cursor_after
        declared = primary.declared_len if primary else 0
        pad_len = primary.pad_len if primary else verdict.padding_excluded_length
        verdict_json = json.dumps(verdict.to_dict(), ensure_ascii=False)
        conn = db.connect()
        try:
            try:
                cur = conn.execute(
                    "INSERT INTO padding_lie_cases("
                    "source_key, shift_id, block_id, feed_id, trace_id, verdict_json, "
                    "pad_len, cursor_before, cursor_after, declared_len, loom_id, deduplicated, status"
                    ") VALUES (?,?,?,?,?,?,?,?,?,?,?,0,'adjudicated')",
                    (
                        source_key,
                        shift,
                        block,
                        feed_id,
                        trace_id,
                        verdict_json,
                        int(pad_len or 0),
                        cursor_before,
                        cursor_after,
                        int(declared or 0),
                        int(loom_id or 1),
                    ),
                )
                conn.commit()
                case_id = int(cur.lastrowid)
            except Exception:
                conn.rollback()
                existing = fetch_case_by_key(source_key)
                if existing is not None:
                    return _result_from_case(existing, deduplicated=True, contention=contention)
                raise
        finally:
            conn.close()

        case_row = fetch_case_by_key(source_key) or {
            "id": case_id,
            "source_key": source_key,
            "shift_id": shift,
            "block_id": block,
            "feed_id": feed_id,
            "trace_id": trace_id,
            "verdict": verdict.to_dict(),
            "pad_len": pad_len,
            "cursor_before": cursor_before,
            "cursor_after": cursor_after,
            "declared_len": declared,
            "loom_id": loom_id or 1,
            "deduplicated": False,
            "status": "adjudicated",
        }
        result = _result_from_case(case_row, deduplicated=False, contention=contention)
        result["trace"] = trace_env
        result["padding_case"]["scrap_ids"] = lie_scrap_ids
        result["surfaces"]["scrap"] = {
            "feed_id": feed_id,
            "padding_lie_scrap_ids": lie_scrap_ids,
            "padding_lie_rows": len(lie_scrap_ids),
            "all_scrap_ids": scrap_ids,
        }
        result["surfaces"]["feed"] = {"feed_id": feed_id, "label": label, "bytes": len(raw)}
        result["surfaces"]["trace"] = {
            "trace_id": trace_id,
            "preview_ok": 0,
            "confirmed_tooth_count": len(verdict.confirmed_teeth),
            "has_padding_lie": True,
        }
        result["surfaces"]["formal"] = {"added": 0, "total": _formal_total(), "note": "甲路径：谎称源不写正式切削册"}
        return result
