"""投喂前规则与页端字段校验。"""

from __future__ import annotations

import re
from dataclasses import dataclass

HEX_RE = re.compile(r"^[0-9a-fA-F]*$")


@dataclass(slots=True)
class IngestRuleResult:
    ok: bool
    messages: list[str]


def validate_label(label: str) -> IngestRuleResult:
    msgs: list[str] = []
    if not label or not label.strip():
        msgs.append("标签不能为空")
    if len(label) > 120:
        msgs.append("标签过长")
    return IngestRuleResult(ok=not msgs, messages=msgs)


def validate_hex_payload(raw_hex: str) -> IngestRuleResult:
    msgs: list[str] = []
    cleaned = raw_hex.strip().replace(" ", "")
    if not cleaned:
        msgs.append("十六进制流不能为空")
    elif len(cleaned) % 2 != 0:
        msgs.append("十六进制长度须为偶数")
    elif not HEX_RE.match(cleaned):
        msgs.append("含有非法十六进制字符")
    elif len(cleaned) // 2 < 32:
        msgs.append("流长度不足以容纳 COMB 头")
    return IngestRuleResult(ok=not msgs, messages=msgs)


def validate_feed_submission(label: str, raw_hex: str) -> IngestRuleResult:
    parts = [validate_label(label), validate_hex_payload(raw_hex)]
    messages = []
    for p in parts:
        messages.extend(p.messages)
    return IngestRuleResult(ok=all(p.ok for p in parts), messages=messages)


def suggest_label_from_hex(raw_hex: str) -> str:
    cleaned = raw_hex.strip()[:12]
    return f"投喂-{cleaned}" if cleaned else "未命名投喂"