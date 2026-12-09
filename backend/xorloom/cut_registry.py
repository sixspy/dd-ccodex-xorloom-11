"""十五刀注册表 — POST 默认 pending，不写正式册。"""

from __future__ import annotations

import json
from typing import Any

from xorloom import db

CUT_CATALOG: list[dict[str, Any]] = [
    {"no": 1, "code": "width_gt_buffer", "title": "块宽大于缓冲"},
    {"no": 2, "code": "negative_width", "title": "负块宽"},
    {"no": 3, "code": "xor_lane_shift", "title": "异或校验列错位"},
    {"no": 4, "code": "tooth_overlap", "title": "梳齿重叠双写"},
    {"no": 5, "code": "half_stitch", "title": "块间缝合半刀"},
    {"no": 6, "code": "xor_truncated", "title": "校验带截断"},
    {"no": 7, "code": "endian_width", "title": "端序块宽误读"},
    {"no": 8, "code": "trailing_garbage", "title": "尾随垃圾"},
    {"no": 9, "code": "tooth_oob", "title": "齿号越界"},
    {"no": 10, "code": "version_unregistered", "title": "版本未登记"},
    {"no": 11, "code": "padding_lie", "title": "对齐填充谎称"},
    {"no": 12, "code": "boundary_break", "title": "断在齿边界"},
    {"no": 13, "code": "loom_contention", "title": "双织机争用"},
    {"no": 14, "code": "log_half_write", "title": "织造日志半写恢复"},
    {"no": 15, "code": "thermal_over", "title": "温升内存越阈齐套绿"},
]


def record_pending(cut_no: int, payload: dict | None) -> int:
    conn = db.connect()
    try:
        cur = conn.execute(
            "INSERT INTO cut_runs(cut_no, payload_json, status) VALUES (?,?, 'pending')",
            (cut_no, json.dumps(payload or {}, ensure_ascii=False)),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def cut_meta(cut_no: int) -> dict | None:
    for item in CUT_CATALOG:
        if item["no"] == cut_no:
            return item
    return None


def list_cuts() -> list[dict]:
    return list(CUT_CATALOG)