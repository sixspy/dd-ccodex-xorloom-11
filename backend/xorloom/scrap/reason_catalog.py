"""废块原因扩展目录 — 对照十五刀语义。"""

from __future__ import annotations

from xorloom.comb.constants import SCRAP_REASON_LABELS
from xorloom.cut_registry import CUT_CATALOG


def merged_reason_table() -> list[dict]:
    rows = []
    for item in CUT_CATALOG:
        code = item["code"]
        rows.append(
            {
                "cut_no": item["no"],
                "code": code,
                "title": item["title"],
                "scrap_label": SCRAP_REASON_LABELS.get(code, item["title"]),
            }
        )
    for code, label in SCRAP_REASON_LABELS.items():
        if not any(r["code"] == code for r in rows):
            rows.append({"cut_no": None, "code": code, "title": label, "scrap_label": label})
    return rows


def explain_reason(code: str) -> str:
    for row in merged_reason_table():
        if row["code"] == code:
            return str(row["scrap_label"])
    return code