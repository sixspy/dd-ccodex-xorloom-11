"""切削迹统计 — 供正式册与预览页摘要。"""

from __future__ import annotations

from collections import Counter
from typing import Any

from xorloom.comb.stream_validator import full_scan
from xorloom.spindle.trace_service import hex_to_bytes


def summarize_trace_row(summary: dict[str, Any]) -> dict[str, Any]:
    teeth = summary.get("teeth") or []
    parity_bad = sum(1 for t in teeth if not t.get("parity_ok", True))
    return {
        "tooth_count": len(teeth),
        "parity_bad": parity_bad,
        "spindle_id": (summary.get("header") or {}).get("spindle_id"),
        "parse_ok": summary.get("parse_ok"),
        "scrap_reasons": summary.get("scrap_reasons") or [],
    }


def counter_scrap_reasons(summaries: list[dict[str, Any]]) -> dict[str, int]:
    c: Counter[str] = Counter()
    for s in summaries:
        for r in s.get("scrap_reasons") or []:
            c[r] += 1
    return dict(c)


def offline_scan_hex(raw_hex: str) -> dict[str, Any]:
    buf = hex_to_bytes(raw_hex)
    report = full_scan(buf)
    return {
        "ok": report.ok,
        "findings": [{"code": f.code, "offset": f.offset, "detail": f.detail} for f in report.findings],
        "bytes": len(buf),
    }