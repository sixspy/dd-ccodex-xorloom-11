"""第十五刀占位之第 13 刀：双织机同缓冲争用禁双成"""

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


@router.get("/api/cuts/13/info")
def cut_info() -> dict[str, Any]:
    meta = cut_meta(13)
    return {"cut": meta, "status": "stub", "writes_formal": False}


@router.post("/api/cuts/13/run")
def cut_run(body: CutPayload) -> dict[str, Any]:
    run_id = record_pending(13, body.model_dump())
    meta = cut_meta(13) or {}
    return {
        "status": "pending",
        "run_id": run_id,
        "cut_no": 13,
        "code": meta.get("code"),
        "title": meta.get("title"),
        "formal_mutated": False,
        "hint": "双织机同缓冲争用禁双成",
    }


def diagnose_buffer(buf: bytes) -> dict[str, Any]:
    """供单元测试与沙箱调用的离线诊断钩。"""
    return {
        "cut_no": 13,
        "code": "loom_contention",
        "byte_len": len(buf),
        "pending_only": True,
    }
