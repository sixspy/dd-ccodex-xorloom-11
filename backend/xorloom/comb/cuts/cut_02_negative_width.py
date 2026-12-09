"""第十五刀占位之第 2 刀：负块宽禁推进梳齿游标"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from xorloom.cut_registry import cut_meta, record_pending

router = APIRouter(tags=["cuts"])


class CutPayload(BaseModel):
    sample_hex: str | None = Field(default=None, description="可选样例十六进制流")
    note: str | None = None
    loom_id: int | None = None
    buffer_cap: int | None = None


@router.get("/api/cuts/02/info")
def cut_info() -> dict[str, Any]:
    meta = cut_meta(2)
    return {"cut": meta, "status": "stub", "writes_formal": False}


@router.post("/api/cuts/02/run")
def cut_run(body: CutPayload) -> dict[str, Any]:
    run_id = record_pending(2, body.model_dump())
    meta = cut_meta(2) or {}
    return {
        "status": "pending",
        "run_id": run_id,
        "cut_no": 2,
        "code": meta.get("code"),
        "title": meta.get("title"),
        "formal_mutated": False,
        "hint": "负块宽禁推进梳齿游标",
    }


def diagnose_buffer(buf: bytes) -> dict[str, Any]:
    """供单元测试与沙箱调用的离线诊断钩。"""
    return {
        "cut_no": 2,
        "code": "negative_width",
        "byte_len": len(buf),
        "pending_only": True,
    }
