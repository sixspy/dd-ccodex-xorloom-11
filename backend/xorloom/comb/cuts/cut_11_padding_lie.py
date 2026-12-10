"""第 11 刀：对齐填充谎称（padding_lie）— 对齐填充谎称禁跳游标。

主链（xorloom-11，复现班次 LOOM-PAD-6 / 块号 COMB-LIE-8）：

    谎称填充识别 → 抗谎称游标停住（填充净推进恒 0）→ 谎称字节隔离废块匣
    → 预览分段不把填充画成切削（preview 红）→ 正式切削册零增（甲路径单一结局）
    → 同源 source_key 并发去重，双请求只落一套账。

``POST /api/cuts/11/run`` 仍遵守母仓约定：顶层 ``status`` 一律 ``pending``、
``record_pending`` 留痕；当请求携带 ``sample_hex`` 时，额外执行并返回完整
xorloom-11 同源裁决（不改变 pending 契约）。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from xorloom.cut_registry import cut_meta, record_pending
from xorloom.comb.padding_lie import (
    CANONICAL_BLOCK_ID,
    CANONICAL_BLOCK_WIDTH,
    CANONICAL_LIE_TOOTH_NO,
    CANONICAL_PAD_LEN,
    CANONICAL_SHIFT_ID,
    adjudicate_padding_lie,
    build_loom_pad_6_stream,
)
from xorloom.spindle.trace_service import hex_to_bytes

router = APIRouter(tags=["cuts"])

_HEX_ALIASES = ("sample_hex", "raw_hex", "payload_hex", "hex", "raw")


class CutPayload(BaseModel):
    model_config = ConfigDict(extra="allow")

    sample_hex: str | None = Field(default=None, description="可选样例十六进制流")
    note: str | None = None
    loom_id: int | None = None
    buffer_cap: int | None = None
    shift_id: str | None = Field(default=None, description="复现班次，如 LOOM-PAD-6")
    block_id: str | None = Field(default=None, description="块号，如 COMB-LIE-8")
    buffer_token: str | None = Field(default=None, description="双织机争用缓冲令牌")
    persist: bool = Field(default=True, description="是否落五页同源账（/inspect 永不落账）")

    def resolved_hex(self) -> str | None:
        data = self.model_dump()
        for key in _HEX_ALIASES:
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value
        return None


@router.get("/api/cuts/11/info")
def cut_info() -> dict[str, Any]:
    meta = cut_meta(11)
    return {
        "cut": meta,
        "status": "implemented_path_a",
        "writes_formal": False,
        "chain": "padding_lie_recognize -> cursor_hold -> scrap_isolate -> trace_red -> formal_zero",
        "canonical_case": {
            "shift_id": CANONICAL_SHIFT_ID,
            "block_id": CANONICAL_BLOCK_ID,
            "pad_len": CANONICAL_PAD_LEN,
            "block_width": CANONICAL_BLOCK_WIDTH,
            "lie_tooth_no": CANONICAL_LIE_TOOTH_NO,
        },
    }


@router.get("/api/cuts/11/cases")
def cut_cases(limit: int = 50) -> dict[str, Any]:
    from xorloom.loom.padding_case import list_cases

    rows = list_cases(limit=limit)
    return {"cases": rows, "count": len(rows)}


@router.post("/api/cuts/11/inspect")
def cut_inspect(body: CutPayload) -> dict[str, Any]:
    """纯离线裁决：不落库、不写五页，只返回同源裁决结果。"""
    sample_hex = body.resolved_hex()
    if not sample_hex:
        raise HTTPException(status_code=400, detail="sample_hex 必填")
    try:
        raw = hex_to_bytes(sample_hex)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="bad_hex") from exc
    verdict = adjudicate_padding_lie(raw, shift_hint=body.shift_id, block_hint=body.block_id)
    return {
        "cut_no": 11,
        "code": "padding_lie",
        "status": "inspected",
        "byte_len": len(raw),
        "has_padding_lie": verdict.has_lie,
        "verdict": verdict.to_dict(),
    }


@router.post("/api/cuts/11/run")
def cut_run(body: CutPayload) -> dict[str, Any]:
    run_id = record_pending(11, body.model_dump())
    meta = cut_meta(11) or {}
    base: dict[str, Any] = {
        "status": "pending",
        "run_id": run_id,
        "cut_no": 11,
        "code": meta.get("code"),
        "title": meta.get("title"),
        "formal_mutated": False,
        "hint": "对齐填充谎称禁跳游标",
    }
    sample_hex = body.resolved_hex()
    if not sample_hex:
        return base

    try:
        raw = hex_to_bytes(sample_hex)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="bad_hex") from exc

    verdict = adjudicate_padding_lie(raw, shift_hint=body.shift_id, block_hint=body.block_id)
    if not verdict.has_lie or not body.persist:
        # 无谎称：仅回裁决，不进 xorloom-11 案例账。
        base["adjudicated"] = True
        base["has_padding_lie"] = verdict.has_lie
        base["verdict"] = verdict.to_dict()
        return base

    from xorloom.loom.padding_case import run_padding_case

    case = run_padding_case(
        raw,
        label=body.note or f"{body.shift_id or CANONICAL_SHIFT_ID}/{body.block_id or CANONICAL_BLOCK_ID}",
        shift_id=body.shift_id,
        block_id=body.block_id,
        loom_id=body.loom_id,
        buffer_token=body.buffer_token,
    )
    base["adjudicated"] = True
    base["has_padding_lie"] = True
    base["formal_mutated"] = False  # 甲路径：正式切削册零增
    base["deduplicated"] = bool(case and case.get("deduplicated"))
    base["padding_case"] = (case or {}).get("padding_case") or case
    return base


def diagnose_buffer(buf: bytes) -> dict[str, Any]:
    """供单元测试与沙箱调用的离线诊断钩。

    对无法构成 COMB 的任意样例（如测试固定传入的 ``b"\\x00\\x01COMB"``）
    保持母仓钩子契约：``cut_no=11`` 且 ``pending_only is True``。
    对真实 LOOM-PAD-6/COMB-LIE-8 谎称流，额外返回完整坐标裁决。
    """
    base = {
        "cut_no": 11,
        "code": "padding_lie",
        "byte_len": len(buf),
        "pending_only": True,
    }
    try:
        verdict = adjudicate_padding_lie(bytes(buf))
    except Exception:
        return base
    if not verdict.valid_header or not verdict.has_lie:
        return base
    lie = verdict.primary_lie()
    return {
        **base,
        "detected": True,
        "padding_lie": True,
        "ok": False,
        "shift_id": verdict.shift_id,
        "block_id": verdict.block_id,
        "pad_len": lie.pad_len if lie else 0,
        "cursor_before": lie.cursor_before if lie else verdict.cursor_before,
        "cursor_after": verdict.cursor_after,
        "padding_net_advance": 0,
        "naive_cursor_after": lie.naive_cursor_after if lie else None,
        "skipped_tooth_nos": list(lie.skipped_tooth_nos) if lie else [],
        "verdict": verdict.to_dict(),
    }
